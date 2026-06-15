/// Data models for Feature Flags and Config Variables.

class FeatureFlag {
  final String name;
  final bool enabled;
  final String description;
  final String targeting;
  final int rolloutPct;
  final double updatedAt;

  const FeatureFlag({
    required this.name,
    required this.enabled,
    this.description = '',
    this.targeting = 'everyone',
    this.rolloutPct = 100,
    this.updatedAt = 0,
  });

  factory FeatureFlag.fromJson(Map<String, dynamic> json) => FeatureFlag(
        name: json['name'] as String,
        enabled: (json['enabled'] as int) == 1,
        description: (json['description'] as String?) ?? '',
        targeting: (json['targeting'] as String?) ?? 'everyone',
        rolloutPct: (json['rollout_pct'] as int?) ?? 100,
        updatedAt: (json['updated_at'] as num?)?.toDouble() ?? 0,
      );

  FeatureFlag copyWith({bool? enabled}) => FeatureFlag(
        name: name,
        enabled: enabled ?? this.enabled,
        description: description,
        targeting: targeting,
        rolloutPct: rolloutPct,
        updatedAt: updatedAt,
      );

  @override
  String toString() =>
      'FeatureFlag(name: $name, enabled: $enabled, targeting: $targeting, rollout: $rolloutPct%)';
}

class RemoteConfig {
  final String key;
  final String rawValue;
  final String valueType;
  final double updatedAt;

  const RemoteConfig({
    required this.key,
    required this.rawValue,
    this.valueType = 'string',
    this.updatedAt = 0,
  });

  factory RemoteConfig.fromJson(Map<String, dynamic> json) => RemoteConfig(
        key: json['key'] as String,
        rawValue: json['value'] as String,
        valueType: (json['value_type'] as String?) ?? 'string',
        updatedAt: (json['updated_at'] as num?)?.toDouble() ?? 0,
      );

  /// Returns the raw string value.
  String asString() => rawValue;

  /// Parses and returns an int, or [defaultValue] on failure.
  int asInt({int defaultValue = 0}) => int.tryParse(rawValue) ?? defaultValue;

  /// Parses and returns a double, or [defaultValue] on failure.
  double asDouble({double defaultValue = 0.0}) =>
      double.tryParse(rawValue) ?? defaultValue;

  /// Parses and returns a bool ("true"/"1"/"yes" → true).
  bool asBool({bool defaultValue = false}) {
    final v = rawValue.toLowerCase();
    if (v == 'true' || v == '1' || v == 'yes') return true;
    if (v == 'false' || v == '0' || v == 'no') return false;
    return defaultValue;
  }

  @override
  String toString() => 'RemoteConfig(key: $key, value: $rawValue, type: $valueType)';
}
