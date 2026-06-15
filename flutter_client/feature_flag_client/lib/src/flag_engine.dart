import 'dart:async';
import 'dart:convert';
import 'dart:math';

import 'package:flutter/foundation.dart';
import 'package:web_socket_channel/web_socket_channel.dart';
import 'package:http/http.dart' as http;

import 'models.dart';

/// Status of the WebSocket connection.
enum ConnectionStatus { disconnected, connecting, connected }

/// The main entry point for the Feature Flag Client.
///
/// Usage:
/// ```dart
/// final engine = FlagEngine(baseUrl: 'http://192.168.1.10:8000');
/// await engine.connect();
///
/// // Check a flag
/// if (engine.isEnabled('dark_mode_beta')) { ... }
///
/// // Get a config
/// final msg = engine.getString('welcome_message', defaultValue: 'Hi!');
///
/// // React to changes
/// engine.onFlagChanged('dark_mode_beta').listen((enabled) { ... });
/// ```
class FlagEngine {
  final String baseUrl;
  final String? userId;
  final Map<String, dynamic> userAttributes;

  // Internal state
  final Map<String, FeatureFlag> _flags   = {};
  final Map<String, RemoteConfig> _configs = {};

  // Stream controllers
  final _flagsController   = StreamController<Map<String, FeatureFlag>>.broadcast();
  final _configsController = StreamController<Map<String, RemoteConfig>>.broadcast();
  final _statusController  = StreamController<ConnectionStatus>.broadcast();
  final _logController     = StreamController<String>.broadcast();

  // Individual flag change streams
  final Map<String, StreamController<bool>> _flagControllers = {};

  WebSocketChannel? _channel;
  Timer? _reconnectTimer;
  ConnectionStatus _status = ConnectionStatus.disconnected;
  bool _disposed = false;

  FlagEngine({
    required this.baseUrl,
    this.userId,
    this.userAttributes = const {},
  });

  // ── Public Getters ──────────────────────────────────────────────────────────

  /// Current flags snapshot (read-only copy).
  Map<String, FeatureFlag> get flags => Map.unmodifiable(_flags);

  /// Current configs snapshot (read-only copy).
  Map<String, RemoteConfig> get configs => Map.unmodifiable(_configs);

  ConnectionStatus get connectionStatus => _status;

  // ── Streams ─────────────────────────────────────────────────────────────────

  /// Emits the full flags map whenever any flag changes.
  Stream<Map<String, FeatureFlag>> get flagsStream => _flagsController.stream;

  /// Emits the full configs map whenever any config changes.
  Stream<Map<String, RemoteConfig>> get configsStream => _configsController.stream;

  /// Emits connection status changes.
  Stream<ConnectionStatus> get statusStream => _statusController.stream;

  /// Debug log stream.
  Stream<String> get logStream => _logController.stream;

  /// Emits a bool whenever a specific flag changes.
  Stream<bool> onFlagChanged(String flagName) {
    _flagControllers.putIfAbsent(
        flagName, () => StreamController<bool>.broadcast());
    return _flagControllers[flagName]!.stream;
  }

  // ── Connection ──────────────────────────────────────────────────────────────

  /// Connect to the server and start listening for real-time updates.
  Future<void> connect() async {
    if (_status == ConnectionStatus.connecting ||
        _status == ConnectionStatus.connected) return;
    _setStatus(ConnectionStatus.connecting);
    await _doConnect();
  }

  Future<void> _doConnect() async {
    if (_disposed) return;
    try {
      final wsUrl = baseUrl.replaceFirst(RegExp(r'^http'), 'ws') + '/ws';
      _log('Connecting to $wsUrl');

      _channel = WebSocketChannel.connect(Uri.parse(wsUrl));
      _setStatus(ConnectionStatus.connected);
      _log('Connected');

      _channel!.stream.listen(
        _onMessage,
        onDone: _onDisconnected,
        onError: (e) {
          _log('WS error: $e');
          _onDisconnected();
        },
        cancelOnError: true,
      );
    } catch (e) {
      _log('Connection failed: $e');
      _onDisconnected();
    }
  }

  void _onDisconnected() {
    if (_disposed) return;
    _setStatus(ConnectionStatus.disconnected);
    _log('Disconnected. Retrying in 5s…');
    _reconnectTimer?.cancel();
    _reconnectTimer = Timer(const Duration(seconds: 5), _doConnect);
  }

  void _onMessage(dynamic raw) {
    try {
      final msg   = jsonDecode(raw as String) as Map<String, dynamic>;
      final event = msg['event'] as String;
      final data  = msg['data'] as Map<String, dynamic>;
      _handleEvent(event, data);
    } catch (e) {
      _log('Parse error: $e');
    }
  }

  void _handleEvent(String event, Map<String, dynamic> data) {
    switch (event) {
      case 'snapshot':
        final flagList   = (data['flags']   as List).cast<Map<String, dynamic>>();
        final configList = (data['configs'] as List).cast<Map<String, dynamic>>();
        for (final f in flagList)   _applyFlag(FeatureFlag.fromJson(f));
        for (final c in configList) _applyConfig(RemoteConfig.fromJson(c));
        _log('Snapshot received: ${_flags.length} flags, ${_configs.length} configs');
        break;

      case 'flag_created':
      case 'flag_updated':
        _applyFlag(FeatureFlag.fromJson(data));
        break;

      case 'flag_deleted':
        final name = data['name'] as String;
        _flags.remove(name);
        _notifyFlagChange(name, false);
        _flagsController.add(Map.unmodifiable(_flags));
        _log('Flag deleted: $name');
        break;

      case 'config_created':
      case 'config_updated':
        _applyConfig(RemoteConfig.fromJson(data));
        break;

      case 'config_deleted':
        final key = data['key'] as String;
        _configs.remove(key);
        _configsController.add(Map.unmodifiable(_configs));
        _log('Config deleted: $key');
        break;
    }
  }

  void _applyFlag(FeatureFlag flag) {
    final prev = _flags[flag.name];
    _flags[flag.name] = flag;
    _flagsController.add(Map.unmodifiable(_flags));
    if (prev == null || prev.enabled != flag.enabled) {
      _notifyFlagChange(flag.name, flag.enabled);
    }
    _log('Flag updated: ${flag.name} → ${flag.enabled ? "ON" : "OFF"}');
  }

  void _applyConfig(RemoteConfig config) {
    _configs[config.key] = config;
    _configsController.add(Map.unmodifiable(_configs));
    _log('Config updated: ${config.key} = ${config.rawValue}');
  }

  void _notifyFlagChange(String name, bool enabled) {
    _flagControllers[name]?.add(enabled);
  }

  // ── Flag Evaluation ─────────────────────────────────────────────────────────

  /// Returns whether a feature flag is enabled for the current user.
  ///
  /// Falls back to [defaultValue] if the flag is not found.
  bool isEnabled(String flagName, {bool defaultValue = false}) {
    final flag = _flags[flagName];
    if (flag == null) return defaultValue;
    return _evaluate(flag);
  }

  bool _evaluate(FeatureFlag flag) {
    if (!flag.enabled) return false;

    // Targeting
    switch (flag.targeting) {
      case 'beta':
        if (userAttributes['beta_user'] != true) return false;
        break;
      case 'internal':
        if (userAttributes['internal'] != true) return false;
        break;
      case 'everyone':
      default:
        break;
    }

    // Percentage rollout — deterministic via hash
    if (flag.rolloutPct < 100) {
      final uid = userId ?? 'anonymous';
      final hash = _djb2('${flag.name}:$uid') % 100;
      if (hash >= flag.rolloutPct) return false;
    }

    return true;
  }

  /// Simple djb2 hash for deterministic bucketing.
  int _djb2(String s) {
    int h = 5381;
    for (final c in s.codeUnits) {
      h = ((h << 5) + h + c) & 0x7FFFFFFF;
    }
    return h.abs();
  }

  // ── Config Access ───────────────────────────────────────────────────────────

  /// Get a config value as String.
  String getString(String key, {String defaultValue = ''}) =>
      _configs[key]?.asString() ?? defaultValue;

  /// Get a config value as int.
  int getInt(String key, {int defaultValue = 0}) =>
      _configs[key]?.asInt(defaultValue: defaultValue) ?? defaultValue;

  /// Get a config value as double.
  double getDouble(String key, {double defaultValue = 0.0}) =>
      _configs[key]?.asDouble(defaultValue: defaultValue) ?? defaultValue;

  /// Get a config value as bool.
  bool getBool(String key, {bool defaultValue = false}) =>
      _configs[key]?.asBool(defaultValue: defaultValue) ?? defaultValue;

  // ── HTTP helpers (for use without WebSocket) ────────────────────────────────

  /// Fetch all flags once (no real-time). Useful for initial load fallback.
  Future<void> fetchOnce() async {
    try {
      final flagsRes   = await http.get(Uri.parse('$baseUrl/flags'));
      final configsRes = await http.get(Uri.parse('$baseUrl/configs'));
      final flagList   = (jsonDecode(flagsRes.body)   as List).cast<Map<String, dynamic>>();
      final configList = (jsonDecode(configsRes.body) as List).cast<Map<String, dynamic>>();
      for (final f in flagList)   _applyFlag(FeatureFlag.fromJson(f));
      for (final c in configList) _applyConfig(RemoteConfig.fromJson(c));
    } catch (e) {
      _log('fetchOnce error: $e');
    }
  }

  // ── Internals ───────────────────────────────────────────────────────────────

  void _setStatus(ConnectionStatus s) {
    _status = s;
    _statusController.add(s);
  }

  void _log(String msg) {
    if (kDebugMode) debugPrint('[FlagEngine] $msg');
    _logController.add(msg);
  }

  /// Disconnect and release resources.
  void dispose() {
    _disposed = true;
    _reconnectTimer?.cancel();
    _channel?.sink.close();
    _flagsController.close();
    _configsController.close();
    _statusController.close();
    _logController.close();
    for (final c in _flagControllers.values) c.close();
  }
}
