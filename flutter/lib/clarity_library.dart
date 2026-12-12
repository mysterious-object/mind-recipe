import 'dart:async';
import 'dart:convert';

import 'package:flutter/services.dart';

import 'app_services.dart';
import 'clarity_store.dart';

/// One serialized library per member. Only compact completion data is synced.
class ClarityLibrary {
  ClarityLibrary(this.store, this.api, this.account);
  final ClarityStore store;
  final MindRecipeApiClient api;
  final AccountSession account;
  Future<void> _pending = Future.value();
  static const _legacyKeys = {
    'saved': 'mind_recipe_generated_lessons',
    'reflections': 'mind_recipe_lesson_reflections',
    'progress': 'mind_recipe_curriculum_progress',
  };
  static const _importOwnerKey = 'mind_recipe_library_import_owner';
  String get _key => '${store.key}_library';
  Future<void> flush() => _pending;

  static const _useBuildCatalog = bool.fromEnvironment('MIND_RECIPE_RELEASE_CATALOG');
  static final _buildModules = rootBundle
      .loadString('assets/clarity/release-catalog.json')
      .then((raw) => jsonDecode(raw) as List);

  Future<void> _network = Future.value();
  bool _active = true;
  void close() {
    _active = false;
  }

  Future<Map<String, dynamic>> update(String action, Map payload) {
    final result = _pending.then((_) => _update(action, payload));
    _pending = result.then<void>((_) {}, onError: (Object _) {});
    return result;
  }

  Future<Map<String, dynamic>> refresh() async {
    final read = _network.then((_) async {
      if (!_active) return;
      final packet = <String, dynamic>{};
      await Future.wait([
        if (!_useBuildCatalog) () async {
          try {
            packet['modules'] = await api.getPublishedModules(token: account.token);
          } on Exception {
            // Keep the last published catalog or use the original bundled course.
          }
        }(),
        () async {
          try {
            packet['progress'] = await api.getCurriculumProgress(
              token: account.token,
            );
          } on Exception {
            /* Use local progress until the next connection. */
          }
        }(),
        () async {
          try {
            packet['practices'] = await api.fetchRecipePractice(
              token: account.token,
            );
            packet['practicesOffline'] = false;
          } on Exception {
            packet['practicesOffline'] = true;
          }
        }(),
      ]);
      if (!_active) return;
      final merged = await update('mergeRemote', packet);
      if (merged['needsSync'] == true && packet.containsKey('progress'))
        await _sendProgress();
    });
    _network = read.catchError((Object _) {});
    await read;
    return update('loadLibrary', {});
  }

  Future<void> _sendProgress() async {
    if (!_active) return;
    try {
      final latest = await api.getCurriculumProgress(token: account.token);
      if (!_active) return;
      final saved = await update('mergeRemote', {'progress': latest});
      if (saved['needsSync'] != true) return;
      final sent = saved['progress'] as Map<String, dynamic>;
      final remote = await api.putCurriculumProgress(
        token: account.token,
        progress: sent,
      );
      if (_active)
        await update('acknowledge', {'progress': remote, 'sent': sent});
    } on Exception {
      /* The durable dirty marker retries on next open. */
    }
  }

  static final _lessonOrder = rootBundle
      .loadString('assets/clarity/lesson-order.json')
      .then((raw) => List<String>.from(jsonDecode(raw) as List));

  Map<String, dynamic> _merge(Map a, Map b) {
    final localTime = DateTime.tryParse(a['updated_at']?.toString() ?? '');
    final remoteTime = DateTime.tryParse(b['updated_at']?.toString() ?? '');
    // Older servers date the empty first-lesson placeholder at read time.
    final emptyDefault = b['current_lesson_id'] == 'lesson-1' &&
        (b['completed_lesson_ids'] as List? ?? []).isEmpty &&
        (b['completed_practice_ids'] as List? ?? []).isEmpty;
    final keepLocal = (emptyDefault &&
            (a['completed_lesson_ids'] as List? ?? []).isNotEmpty) ||
        (localTime != null &&
            (remoteTime == null || localTime.isAfter(remoteTime)));
    return {
      ...a.cast<String, dynamic>(),
      ...b.cast<String, dynamic>(),
      if (keepLocal) ...a.cast<String, dynamic>(),
      for (final key in ['completed_lesson_ids', 'completed_practice_ids'])
        key: {...?a[key] as List?, ...?b[key] as List?}.toList(),
    };
  }

  Future<Map<String, dynamic>> _update(String action, Map payload) async {
    final raw = await store.storage.read(key: _key);
    final library = raw == null
        ? <String, dynamic>{}
        : jsonDecode(raw) as Map<String, dynamic>;
    if (_useBuildCatalog) library['modules'] = await _buildModules;
    final progress = Map<String, dynamic>.from(library['progress'] ?? {});
    if (action == 'importLibrary' || action == 'loadLibrary') {
      final imported = await store.storage.read(key: _importOwnerKey);
      final available =
          imported == null &&
          !library.containsKey('importedLegacy') &&
          (await Future.wait(
            _legacyKeys.values.map(
              (key) => store.storage.containsKey(key: key),
            ),
          )).contains(true);
      library['legacyAvailable'] = available;
      if (action == 'importLibrary' && available) {
        for (final entry in _legacyKeys.entries) {
          final old = await store.storage.read(key: entry.value);
          if (old == null || old.isEmpty) continue;
          final value = jsonDecode(old);
          if (entry.key == 'progress') {
            library['progress'] = _merge(value as Map, progress);
          } else if (entry.key == 'reflections') {
            library['reflections'] = {
              ...value as Map,
              ...?library['reflections'] as Map?,
            };
          } else {
            library['saved'] = value;
          }
        }
        library['importedLegacy'] = true;
        library['legacyAvailable'] = false;
      }
      if (action == 'importLibrary' && library['progress'] != null)
        library['needsSync'] = true;
    } else if (action == 'mergeRemote' || action == 'acknowledge') {
      if (payload['progress'] is Map)
        library['progress'] = _merge(progress, payload['progress']);
      if (payload.containsKey('modules')) library['modules'] = payload['modules'];
      if (payload.containsKey('practices'))
        library['practices'] = payload['practices'];
      if (payload.containsKey('practicesOffline'))
        library['practicesOffline'] = payload['practicesOffline'];
      if (action == 'acknowledge' &&
          jsonEncode(progress) == jsonEncode(payload['sent'])) {
        library['needsSync'] = false;
      }
    } else if (action == 'saveReflection') {
      final notes = Map<String, dynamic>.from(library['reflections'] ?? {});
      notes[payload['id'] as String] = payload['text'] as String;
      library['reflections'] = notes;
    } else if (action == 'completeLesson') {
      library['progress'] = {
        ...progress,
        'curriculum_version': '2026.12.04',
        'completed_lesson_ids': {
          ...?progress['completed_lesson_ids'] as List?,
          payload['id'] as String,
        }.toList(),
        'completed_practice_ids': progress['completed_practice_ids'] ?? [],
        'current_lesson_id': payload['next'] as String,
        'updated_at': DateTime.now().toUtc().toIso8601String(),
      };
      library['needsSync'] = true;
    }
    // Repair pointers persisted by 2164 or invalidated by a cross-device merge.
    final merged = library['progress'] as Map?;
    final completed = (merged?['completed_lesson_ids'] as List? ?? []).toSet();
    final current = merged?['current_lesson_id'] as String?;
    var repaired = false;
    if (merged != null && completed.isNotEmpty &&
        (current == null || completed.contains(current))) {
      final modules = library['modules'] as List?;
      final order = modules == null ? await _lessonOrder : <String>[
        for (final module in modules)
          for (final lesson in module['lessons']) lesson['id'] as String,
      ];
      final start = current == null ? 0 : order.indexOf(current) + 1;
      final following = [...order.skip(start), ...order.take(start)];
      final index = following.indexWhere((id) => !completed.contains(id));
      final next = index < 0 ? null : following[index];
      if (current != next) {
        merged['current_lesson_id'] = next;
        merged['curriculum_version'] = '2026.12.04';
        merged['updated_at'] = DateTime.now().toUtc().toIso8601String();
        library['needsSync'] = true;
        repaired = true;
      }
    }
    if (action == 'loadLibrary' && !repaired) return library;
    final stored = _useBuildCatalog ? (Map.of(library)..remove('modules')) : library;
    await store.storage.write(key: _key, value: jsonEncode(stored));
    if (library['importedLegacy'] == true) {
      await store.storage.write(key: _importOwnerKey, value: store.owner);
    }
    if (library['needsSync'] == true &&
        (action == 'completeLesson' || action == 'importLibrary')) {
      _network = _network
          .then((_) => _sendProgress())
          .catchError((Object _) {});
    }
    return library;
  }
}
