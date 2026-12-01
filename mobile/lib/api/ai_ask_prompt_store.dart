/// Persist AI-ask prompts locally (design/182) and sync per account (design/515).
library;

import 'dart:async';
import 'dart:convert';

import 'package:shared_preferences/shared_preferences.dart';

import 'ai_ask_prompt_models.dart';
import 'client.dart';

abstract class AiAskPromptStore {
  Future<List<AiAskPrompt>> load();

  Future<void> save(List<AiAskPrompt> prompts);

  Future<bool> isSeeded();

  Future<void> setSeeded(bool value);

  /// design/514 — at most one saved prompt is pinned as the active prefix.
  Future<String?> loadPinnedId();

  Future<void> setPinnedId(String? id);

  /// design/515 — last local edit timestamp (UTC ISO) for cross-device sync.
  Future<String?> loadUpdatedAt();

  Future<void> setUpdatedAt(String? iso);

  /// design/515 — apply a remote snapshot without triggering another push.
  Future<void> applyRemote({
    required List<AiAskPrompt> prompts,
    required String? pinnedId,
    required String? updatedAt,
  });
}

String _nextMonotonicUtcIso(String? previous) {
  final now = DateTime.now().toUtc();
  if (previous == null || previous.trim().isEmpty) {
    return now.toIso8601String();
  }
  final prev = DateTime.tryParse(previous.trim())?.toUtc();
  if (prev != null && !now.isAfter(prev)) {
    return prev.add(const Duration(milliseconds: 1)).toIso8601String();
  }
  return now.toIso8601String();
}

int _compareIso(String? a, String? b) {
  final da = a == null ? null : DateTime.tryParse(a.trim())?.toUtc();
  final db = b == null ? null : DateTime.tryParse(b.trim())?.toUtc();
  if (da == null && db == null) return 0;
  if (da == null) return -1;
  if (db == null) return 1;
  return da.compareTo(db);
}

typedef AiPromptsFetch = Future<AiPromptsRemote> Function();
typedef AiPromptsPush = Future<AiPromptsRemote> Function({
  required List<AiAskPrompt> prompts,
  required String? pinnedId,
  required String updatedAt,
});

/// design/515 — lightweight event-driven sync (login, AI-ask open, edit/pin).
/// Never polls in the background.
class AiAskPromptSync {
  AiAskPromptSync._();

  static final AiAskPromptSync instance = AiAskPromptSync._();

  AiPromptsFetch? _fetch;
  AiPromptsPush? _push;
  String? _uid;

  bool get isBound => _fetch != null && _push != null && _uid != null;

  void bindClient(AsrClient? client, {String? uid}) {
    final cleanUid = (uid ?? '').trim();
    if (client == null || cleanUid.isEmpty) {
      clearSession();
      return;
    }
    _uid = cleanUid;
    _fetch = client.fetchAiPrompts;
    _push = client.pushAiPrompts;
  }

  void bindForTest({
    required String uid,
    required AiPromptsFetch fetch,
    required AiPromptsPush push,
  }) {
    _uid = uid;
    _fetch = fetch;
    _push = push;
  }

  void clearSession() {
    _uid = null;
    _fetch = null;
    _push = null;
  }

  /// Pull remote prompts/pin. Returns true if local state was updated from remote.
  Future<bool> pullFromServer({AiAskPromptStore? store}) async {
    final fetch = _fetch;
    if (fetch == null) return false;
    final local = store ?? PrefsAiAskPromptStore();
    try {
      final remote = await fetch();
      final localPrompts = await local.load();
      final localPin = await local.loadPinnedId();
      final localAt = await local.loadUpdatedAt();
      if (remote.hasData) {
        if (localAt == null || _compareIso(remote.updatedAt, localAt) >= 0) {
          final changed = _changed(
            localPrompts,
            localPin,
            remote.prompts,
            remote.pinnedId,
          );
          await local.applyRemote(
            prompts: remote.prompts,
            pinnedId: remote.pinnedId,
            updatedAt: remote.updatedAt,
          );
          return changed;
        }
        // Local was edited more recently (e.g. while offline) -> push up.
        await pushFromLocal(store: local);
        return false;
      }
      // Server has never stored prompts for this account yet.
      if (localPrompts.isNotEmpty || localAt != null) {
        await pushFromLocal(store: local);
      }
      return false;
    } catch (_) {
      return false;
    }
  }

  Future<void> pushFromLocal({AiAskPromptStore? store}) async {
    final push = _push;
    if (push == null) return;
    final local = store ?? PrefsAiAskPromptStore();
    try {
      final prompts = await local.load();
      final pin = await local.loadPinnedId();
      var at = await local.loadUpdatedAt();
      if (at == null) {
        at = _nextMonotonicUtcIso(null);
        await local.setUpdatedAt(at);
      }
      final res = await push(prompts: prompts, pinnedId: pin, updatedAt: at);
      if (!res.applied && res.hasData) {
        await local.applyRemote(
          prompts: res.prompts,
          pinnedId: res.pinnedId,
          updatedAt: res.updatedAt,
        );
      }
    } catch (_) {
      // Offline or transient error: local copy stays intact, next open/edit retries.
    }
  }

  static bool _changed(
    List<AiAskPrompt> a,
    String? pinA,
    List<AiAskPrompt> b,
    String? pinB,
  ) {
    if (pinA != pinB || a.length != b.length) return true;
    for (var i = 0; i < a.length; i++) {
      if (a[i].id != b[i].id || a[i].body != b[i].body) return true;
    }
    return false;
  }
}

class PrefsAiAskPromptStore implements AiAskPromptStore {
  PrefsAiAskPromptStore({SharedPreferences? prefs}) : _prefs = prefs;

  SharedPreferences? _prefs;

  Future<SharedPreferences> _ready() async {
    return _prefs ??= await SharedPreferences.getInstance();
  }

  @override
  Future<List<AiAskPrompt>> load() async {
    final p = await _ready();
    final raw = p.getString(kAiAskPromptsPrefsKey);
    if (raw == null || raw.trim().isEmpty) return const [];
    try {
      final decoded = jsonDecode(raw);
      if (decoded is! List) return const [];
      final out = <AiAskPrompt>[];
      for (final item in decoded) {
        final prompt = AiAskPrompt.fromJson(item);
        if (prompt != null) out.add(prompt);
      }
      return out;
    } catch (_) {
      return const [];
    }
  }

  @override
  Future<void> save(List<AiAskPrompt> prompts) async {
    final p = await _ready();
    final encoded = jsonEncode(prompts.map((e) => e.toJson()).toList());
    await p.setString(kAiAskPromptsPrefsKey, encoded);
    final at = _nextMonotonicUtcIso(p.getString(kAiAskPromptsUpdatedAtPrefsKey));
    await p.setString(kAiAskPromptsUpdatedAtPrefsKey, at);
    if (AiAskPromptSync.instance.isBound) {
      unawaited(AiAskPromptSync.instance.pushFromLocal(store: this));
    }
  }

  @override
  Future<bool> isSeeded() async {
    final p = await _ready();
    return p.getBool(kAiAskSeededPrefsKey) ?? false;
  }

  @override
  Future<void> setSeeded(bool value) async {
    final p = await _ready();
    await p.setBool(kAiAskSeededPrefsKey, value);
  }

  @override
  Future<String?> loadPinnedId() async {
    final p = await _ready();
    final raw = (p.getString(kAiAskPinnedPromptIdPrefsKey) ?? '').trim();
    return raw.isEmpty ? null : raw;
  }

  @override
  Future<void> setPinnedId(String? id) async {
    final p = await _ready();
    final clean = (id ?? '').trim();
    if (clean.isEmpty) {
      await p.remove(kAiAskPinnedPromptIdPrefsKey);
    } else {
      await p.setString(kAiAskPinnedPromptIdPrefsKey, clean);
    }
    final at = _nextMonotonicUtcIso(p.getString(kAiAskPromptsUpdatedAtPrefsKey));
    await p.setString(kAiAskPromptsUpdatedAtPrefsKey, at);
    if (AiAskPromptSync.instance.isBound) {
      unawaited(AiAskPromptSync.instance.pushFromLocal(store: this));
    }
  }

  @override
  Future<String?> loadUpdatedAt() async {
    final p = await _ready();
    final raw = (p.getString(kAiAskPromptsUpdatedAtPrefsKey) ?? '').trim();
    return raw.isEmpty ? null : raw;
  }

  @override
  Future<void> setUpdatedAt(String? iso) async {
    final p = await _ready();
    final clean = (iso ?? '').trim();
    if (clean.isEmpty) {
      await p.remove(kAiAskPromptsUpdatedAtPrefsKey);
    } else {
      await p.setString(kAiAskPromptsUpdatedAtPrefsKey, clean);
    }
  }

  @override
  Future<void> applyRemote({
    required List<AiAskPrompt> prompts,
    required String? pinnedId,
    required String? updatedAt,
  }) async {
    final p = await _ready();
    final encoded = jsonEncode(prompts.map((e) => e.toJson()).toList());
    await p.setString(kAiAskPromptsPrefsKey, encoded);
    await p.setBool(kAiAskSeededPrefsKey, true);
    final cleanPin = (pinnedId ?? '').trim();
    if (cleanPin.isEmpty) {
      await p.remove(kAiAskPinnedPromptIdPrefsKey);
    } else {
      await p.setString(kAiAskPinnedPromptIdPrefsKey, cleanPin);
    }
    final cleanAt = (updatedAt ?? '').trim();
    if (cleanAt.isEmpty) {
      await p.remove(kAiAskPromptsUpdatedAtPrefsKey);
    } else {
      await p.setString(kAiAskPromptsUpdatedAtPrefsKey, cleanAt);
    }
  }
}

class MemoryAiAskPromptStore implements AiAskPromptStore {
  MemoryAiAskPromptStore({
    List<AiAskPrompt>? initial,
    bool seeded = false,
    String? pinnedId,
    String? updatedAt,
    bool syncWhenBound = false,
  })  : _prompts = initial == null ? [] : List.of(initial),
        _seeded = seeded,
        _pinnedId = pinnedId,
        _updatedAt = updatedAt,
        _syncWhenBound = syncWhenBound;

  List<AiAskPrompt> _prompts;
  bool _seeded;
  String? _pinnedId;
  String? _updatedAt;
  final bool _syncWhenBound;

  @override
  Future<List<AiAskPrompt>> load() async => List.unmodifiable(_prompts);

  @override
  Future<void> save(List<AiAskPrompt> prompts) async {
    _prompts = List.of(prompts);
    _updatedAt = _nextMonotonicUtcIso(_updatedAt);
    if (_syncWhenBound && AiAskPromptSync.instance.isBound) {
      unawaited(AiAskPromptSync.instance.pushFromLocal(store: this));
    }
  }

  @override
  Future<bool> isSeeded() async => _seeded;

  @override
  Future<void> setSeeded(bool value) async {
    _seeded = value;
  }

  @override
  Future<String?> loadPinnedId() async => _pinnedId;

  @override
  Future<void> setPinnedId(String? id) async {
    final clean = (id ?? '').trim();
    _pinnedId = clean.isEmpty ? null : clean;
    _updatedAt = _nextMonotonicUtcIso(_updatedAt);
    if (_syncWhenBound && AiAskPromptSync.instance.isBound) {
      unawaited(AiAskPromptSync.instance.pushFromLocal(store: this));
    }
  }

  @override
  Future<String?> loadUpdatedAt() async => _updatedAt;

  @override
  Future<void> setUpdatedAt(String? iso) async {
    final clean = (iso ?? '').trim();
    _updatedAt = clean.isEmpty ? null : clean;
  }

  @override
  Future<void> applyRemote({
    required List<AiAskPrompt> prompts,
    required String? pinnedId,
    required String? updatedAt,
  }) async {
    _prompts = List.of(prompts);
    _seeded = true;
    final cleanPin = (pinnedId ?? '').trim();
    _pinnedId = cleanPin.isEmpty ? null : cleanPin;
    final cleanAt = (updatedAt ?? '').trim();
    _updatedAt = cleanAt.isEmpty ? null : cleanAt;
  }
}

/// Load prompts; seed example once when empty and never seeded (182 J8).
Future<List<AiAskPrompt>> loadAiAskPromptsEnsuringSeed(
  AiAskPromptStore store,
) async {
  final seeded = await store.isSeeded();
  final list = await store.load();
  if (list.isEmpty && !seeded) {
    final seed = AiAskPrompt(
      id: newAiAskPromptId(),
      body: kAiAskSeedPromptBody,
      createdAt: DateTime.now().toUtc().toIso8601String(),
    );
    await store.applyRemote(
      prompts: [seed],
      pinnedId: await store.loadPinnedId(),
      updatedAt: await store.loadUpdatedAt(),
    );
    return [seed];
  }
  return list;
}
