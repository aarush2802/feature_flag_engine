import 'package:flutter/material.dart';
import 'package:feature_flag_client/feature_flag_client.dart';

// Change this to your server's IP/hostname
const String kServerUrl = 'http://127.0.0.1:8000';

void main() {
  runApp(const FlagDemoApp());
}

class FlagDemoApp extends StatelessWidget {
  const FlagDemoApp({super.key});

  @override
  Widget build(BuildContext context) {
    return MaterialApp(
      title: 'Flag Engine Demo',
      theme: ThemeData.dark(useMaterial3: true).copyWith(
        colorScheme: ColorScheme.fromSeed(
          seedColor: Colors.deepPurple,
          brightness: Brightness.dark,
        ),
      ),
      home: const FlagDemoHome(),
    );
  }
}

class FlagDemoHome extends StatefulWidget {
  const FlagDemoHome({super.key});

  @override
  State<FlagDemoHome> createState() => _FlagDemoHomeState();
}

class _FlagDemoHomeState extends State<FlagDemoHome> {
  late final FlagEngine _engine;
  ConnectionStatus _status = ConnectionStatus.disconnected;
  Map<String, FeatureFlag> _flags   = {};
  Map<String, RemoteConfig> _configs = {};

  @override
  void initState() {
    super.initState();
    _engine = FlagEngine(
      baseUrl: kServerUrl,
      userId: 'user_arush_001',
      userAttributes: {'beta_user': true},
    );

    _engine.statusStream.listen((s) => setState(() => _status = s));
    _engine.flagsStream.listen((f)  => setState(() => _flags = f));
    _engine.configsStream.listen((c) => setState(() => _configs = c));

    _engine.connect();
  }

  @override
  void dispose() {
    _engine.dispose();
    super.dispose();
  }

  Color get _statusColor => switch (_status) {
        ConnectionStatus.connected    => Colors.green,
        ConnectionStatus.connecting   => Colors.orange,
        ConnectionStatus.disconnected => Colors.red,
      };

  String get _statusLabel => switch (_status) {
        ConnectionStatus.connected    => '● Connected',
        ConnectionStatus.connecting   => '◌ Connecting…',
        ConnectionStatus.disconnected => '○ Disconnected',
      };

  @override
  Widget build(BuildContext context) {
    final welcomeMsg     = _engine.getString('welcome_message', defaultValue: 'Welcome!');
    final maxAttempts    = _engine.getInt('max_login_attempts', defaultValue: 5);
    final darkModeOn     = _engine.isEnabled('dark_mode_beta');
    final checkoutOn     = _engine.isEnabled('new_checkout_flow');
    final aiOn           = _engine.isEnabled('ai_recommendations');

    return Scaffold(
      appBar: AppBar(
        title: const Text('🚀 Flag Engine Demo'),
        actions: [
          Padding(
            padding: const EdgeInsets.symmetric(horizontal: 12),
            child: Chip(
              label: Text(_statusLabel, style: TextStyle(color: _statusColor, fontSize: 12)),
              backgroundColor: _statusColor.withOpacity(0.1),
              side: BorderSide(color: _statusColor),
            ),
          ),
        ],
      ),
      body: ListView(
        padding: const EdgeInsets.all(16),
        children: [
          // ── Welcome Banner ──────────────────────────────────────────────────
          _SectionCard(
            title: 'Remote Config Values',
            icon: Icons.settings_remote,
            color: Colors.blue,
            children: [
              _ConfigRow('welcome_message', welcomeMsg, Icons.chat_bubble_outline),
              _ConfigRow('max_login_attempts', '$maxAttempts', Icons.lock_outline),
              _ConfigRow('api_timeout_ms',
                  _engine.getString('api_timeout_ms', defaultValue: '–'), Icons.timer_outlined),
            ],
          ),

          const SizedBox(height: 16),

          // ── Feature Flags ───────────────────────────────────────────────────
          _SectionCard(
            title: 'Feature Flags (Live)',
            icon: Icons.toggle_on_outlined,
            color: Colors.purple,
            children: [
              _FlagTile(
                name: 'new_checkout_flow',
                enabled: checkoutOn,
                description: 'Redesigned checkout UX',
              ),
              _FlagTile(
                name: 'dark_mode_beta',
                enabled: darkModeOn,
                description: 'Dark theme experiment',
              ),
              _FlagTile(
                name: 'ai_recommendations',
                enabled: aiOn,
                description: 'ML-powered suggestions',
              ),
            ],
          ),

          const SizedBox(height: 16),

          // ── All Flags Raw View ──────────────────────────────────────────────
          _SectionCard(
            title: 'All Flags (${_flags.length})',
            icon: Icons.list_alt,
            color: Colors.teal,
            children: _flags.isEmpty
                ? [const Text('No flags loaded yet', style: TextStyle(color: Colors.grey))]
                : _flags.values.map((f) => _FlagTile(
                      name: f.name,
                      enabled: _engine.isEnabled(f.name),
                      description: '${f.targeting} | ${f.rolloutPct}% rollout',
                    )).toList(),
          ),

          const SizedBox(height: 16),

          // ── Tip ─────────────────────────────────────────────────────────────
          Container(
            padding: const EdgeInsets.all(12),
            decoration: BoxDecoration(
              color: Colors.amber.withOpacity(0.1),
              borderRadius: BorderRadius.circular(12),
              border: Border.all(color: Colors.amber.withOpacity(0.4)),
            ),
            child: const Row(
              children: [
                Icon(Icons.info_outline, color: Colors.amber, size: 18),
                SizedBox(width: 8),
                Expanded(
                  child: Text(
                    'Toggle a flag in the TUI dashboard — this app updates instantly via WebSocket!',
                    style: TextStyle(color: Colors.amber, fontSize: 13),
                  ),
                ),
              ],
            ),
          ),
        ],
      ),
    );
  }
}

// ─── Reusable Widgets ──────────────────────────────────────────────────────────

class _SectionCard extends StatelessWidget {
  final String title;
  final IconData icon;
  final Color color;
  final List<Widget> children;

  const _SectionCard({
    required this.title,
    required this.icon,
    required this.color,
    required this.children,
  });

  @override
  Widget build(BuildContext context) {
    return Card(
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12)),
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                Icon(icon, color: color, size: 18),
                const SizedBox(width: 8),
                Text(title,
                    style: TextStyle(
                        fontWeight: FontWeight.bold, color: color, fontSize: 15)),
              ],
            ),
            const Divider(height: 20),
            ...children,
          ],
        ),
      ),
    );
  }
}

class _FlagTile extends StatelessWidget {
  final String name;
  final bool enabled;
  final String description;

  const _FlagTile({
    required this.name,
    required this.enabled,
    required this.description,
  });

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 6),
      child: Row(
        children: [
          Icon(
            enabled ? Icons.toggle_on : Icons.toggle_off,
            color: enabled ? Colors.green : Colors.grey,
            size: 28,
          ),
          const SizedBox(width: 10),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(name, style: const TextStyle(fontWeight: FontWeight.w600)),
                Text(description, style: const TextStyle(color: Colors.grey, fontSize: 12)),
              ],
            ),
          ),
          Container(
            padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
            decoration: BoxDecoration(
              color: (enabled ? Colors.green : Colors.grey).withOpacity(0.15),
              borderRadius: BorderRadius.circular(8),
              border: Border.all(
                  color: (enabled ? Colors.green : Colors.grey).withOpacity(0.5)),
            ),
            child: Text(
              enabled ? 'ON' : 'OFF',
              style: TextStyle(
                  color: enabled ? Colors.green : Colors.grey,
                  fontSize: 11,
                  fontWeight: FontWeight.bold),
            ),
          ),
        ],
      ),
    );
  }
}

class _ConfigRow extends StatelessWidget {
  final String configKey;
  final String value;
  final IconData icon;

  const _ConfigRow(this.configKey, this.value, this.icon);

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 6),
      child: Row(
        children: [
          Icon(icon, size: 18, color: Colors.blue.withOpacity(0.7)),
          const SizedBox(width: 10),
          Expanded(child: Text(configKey, style: const TextStyle(fontWeight: FontWeight.w500))),
          Text(value,
              style: const TextStyle(
                  color: Colors.white70, fontFamily: 'monospace', fontSize: 13)),
        ],
      ),
    );
  }
}
