import 'dart:async';
import 'dart:convert';

import 'package:flutter/services.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mind_recipe/app_services.dart';
import 'package:mind_recipe/clarity_library.dart';
import 'package:mind_recipe/clarity_store.dart';

class _DelayedApi extends MindRecipeApiClient {
  @override
  Future<List<dynamic>> getPublishedModules({required String token}) async => throw Exception('offline');
  final pending = Completer<Map<String, dynamic>>();
  @override
  Future<Map<String, dynamic>> getCurriculumProgress({required String token}) =>
      pending.future;
  @override
  Future<Map<String, dynamic>> putCurriculumProgress({
    required String token,
    required Map<String, dynamic> progress,
  }) => pending.future;
  @override
  Future<List<Map<String, dynamic>>> fetchRecipePractice({
    required String token,
  }) async => throw Exception('offline');
}

class _ResumeApi extends MindRecipeApiClient {
  Map<String, dynamic> remote = {
    'curriculum_version': '2026.08.24',
    'current_lesson_id': 'lesson-1',
    'completed_lesson_ids': <String>[],
    'completed_practice_ids': <String>[],
    'updated_at': '2099-01-01T00:00:00Z',
  };
  bool online = false;
  List<dynamic> modules = [];
  @override
  Future<List<dynamic>> getPublishedModules({required String token}) async {
    if (modules.isEmpty || !online) throw Exception('offline');
    return modules;
  }


  @override
  Future<Map<String, dynamic>> getCurriculumProgress({required String token}) async {
    if (!online) throw Exception('offline');
    return remote;
  }

  @override
  Future<Map<String, dynamic>> putCurriculumProgress({
    required String token, required Map<String, dynamic> progress,
  }) async => remote = Map.of(progress);

  @override
  Future<List<Map<String, dynamic>>> fetchRecipePractice({required String token}) async => [];
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  const email = 'resume@example.invalid';
  ClarityLibrary library(_ResumeApi api) => ClarityLibrary(
    ClarityStore(email), api,
    AccountSession(token: 'test', email: email, displayName: 'Member'),
  );

  test('offline completion resumes at the next lesson after first sync and relaunch', () async {
    FlutterSecureStorage.setMockInitialValues({});
    final api = _ResumeApi();
    final first = library(api);
    await first.update('completeLesson', {'id': 'lesson-1', 'next': 'lesson-2'});
    await first.refresh();
    first.close();
    api.online = true;
    final reopened = library(api);
    final saved = await reopened.refresh();
    expect(saved['needsSync'], false);
    expect(api.remote['current_lesson_id'], 'lesson-2');
    expect(api.remote['curriculum_version'], '2026.12.04');
    expect(api.remote['completed_lesson_ids'], ['lesson-1']);
    // A real, newer session can still advance the member on another device.
    api.remote = {...api.remote, 'current_lesson_id': 'lesson-3',
      'completed_lesson_ids': ['lesson-1', 'lesson-2'], 'updated_at': '2099-01-02T00:00:00Z'};
    expect((await reopened.refresh())['progress']['current_lesson_id'], 'lesson-3');
  });

  test('published lessons are available offline and included in resume order', () async {
    FlutterSecureStorage.setMockInitialValues({});
    final api = _ResumeApi()
      ..online = true
      ..modules = [
        {
          'id': 'recognize', 'name': 'Recognize',
          'lessons': [{'id': 'lesson-1'}],
        },
        {
          'id': 'module-extra', 'name': 'Practice',
          'lessons': [{'id': 'module-extra-first'}],
        },
      ];
    final first = library(api);
    await first.refresh();
    first.close();
    api.online = false;
    final reopened = library(api);
    expect((await reopened.refresh())['modules'], api.modules);
    final saved = await reopened.update('completeLesson', {'id': 'lesson-1', 'next': 'lesson-1'});
    expect(saved['progress']['current_lesson_id'], 'module-extra-first');
    reopened.close();
  });

  test('release build loads its own catalog over stale cached and server catalogs', () async {
    final expected = jsonDecode(await rootBundle.loadString('assets/clarity/release-catalog.json'));
    final stale = [{'id': 'stale', 'name': 'Old content', 'lessons': []}];
    FlutterSecureStorage.setMockInitialValues({
      '${ClarityStore(email).key}_library': jsonEncode({'modules': stale}),
    });
    final api = _ResumeApi()..online = true..modules = stale;
    final app = library(api);
    expect((await app.update('loadLibrary', {}))['modules'], expected);
    expect((await app.refresh())['modules'], expected);
    app.close();
  }, skip: !const bool.fromEnvironment('MIND_RECIPE_RELEASE_CATALOG'));

  test('an existing completed resume pointer is repaired and uploaded', () async {
    final stale = {
      'curriculum_version': '2026.08.24', 'current_lesson_id': 'lesson-11',
      'completed_lesson_ids': ['lesson-11', 'lesson-12'], 'updated_at': '2026-01-01T00:00:00Z',
    };
    FlutterSecureStorage.setMockInitialValues({
      '${ClarityStore(email).key}_library': jsonEncode({'progress': stale}),
    });
    final api = _ResumeApi()
      ..remote = stale
      ..online = true;
    final app = library(api);
    expect((await app.update('loadLibrary', {}))['progress']['current_lesson_id'], 'recipe-3.2');
    expect((await app.refresh())['needsSync'], false);
    expect(api.remote['current_lesson_id'], 'recipe-3.2');
    expect(api.remote['completed_lesson_ids'], containsAll(['lesson-11', 'lesson-12']));
  });

  test('offline completion, imported lessons and private notes stay with their member', () async {
    FlutterSecureStorage.setMockInitialValues({
      'mind_recipe_generated_lessons': '[{"id":"saved-1","title":"Saved"}]',
      'mind_recipe_lesson_reflections': '{"lesson-1":"Previous reflection"}',
      'mind_recipe_curriculum_progress':
          '{"completed_practice_ids":["grounding"]}',
    });
    final api = _DelayedApi();
    ClarityLibrary member(String email) => ClarityLibrary(
      ClarityStore(email),
      api,
      AccountSession(token: email, email: email, displayName: 'Member'),
    );
    final first = member('a@example.invalid');
    final refresh = first.refresh();
    expect((await first.update('loadLibrary', {}))['legacyAvailable'], true);
    await first.update('importLibrary', {});
    await first.update('saveReflection', {'id': 'lesson-2', 'text': 'Private'});
    await first.update('completeLesson', {
      'id': 'lesson-1',
      'next': 'lesson-2',
    });
    first.close();
    await first.flush();
    final second = await member('b@example.invalid').update('loadLibrary', {});
    expect(second['legacyAvailable'], false);
    expect(second['reflections'], isNull);
    expect(second['saved'], isNull);
    expect(second['progress'], isNull);
    api.pending.completeError(Exception('offline'));
    await refresh;
    final restored = await member('a@example.invalid')
        .update('loadLibrary', {});
    expect(restored['saved'][0]['id'], 'saved-1');
    expect(restored['reflections'], {
      'lesson-1': 'Previous reflection',
      'lesson-2': 'Private',
    });
    expect(restored['progress']['completed_practice_ids'], ['grounding']);
    expect(restored['progress']['completed_lesson_ids'], ['lesson-1']);
    expect(restored['needsSync'], true);
  });
}
