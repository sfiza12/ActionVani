
import 'package:flutter_test/flutter_test.dart';
import 'package:drift/native.dart';

import 'package:mobile_app/database/app_database.dart';
import 'package:mobile_app/database/session_dao.dart';

void main() {
  late AppDatabase database;
  late SessionDao sessionDao;

  setUp(() {
    database = AppDatabase(NativeDatabase.memory());
    sessionDao = SessionDao(database);
  });

  tearDown(() async {
    await database.close();
  });

  group('SessionDao Tests', () {
    test('Inserts a session', () async {
      final id = await sessionDao.insertSession('session_001');

      expect(id, greaterThan(0));
    });

    test('Retrieves all sessions', () async {
      await sessionDao.insertSession('session_001');
      await sessionDao.insertSession('session_002');

      final sessions = await sessionDao.getAllSessions();

      expect(sessions.length, 2);
    });

    test('Retrieves a session by session ID', () async {
      await sessionDao.insertSession('session_001');

      final session =
          await sessionDao.getSessionById('session_001');

      expect(session, isNotNull);
      expect(session!.sessionId, 'session_001');
    });

    test('Updates session status', () async {
      await sessionDao.insertSession('session_001');

      final updated = await sessionDao.updateSessionStatus(
        'session_001',
        'completed',
      );

      final session =
          await sessionDao.getSessionById('session_001');

      expect(updated, isTrue);
      expect(session!.status, 'completed');
    });

    test('Deletes a session', () async {
      await sessionDao.insertSession('session_001');

      final deleted =
          await sessionDao.deleteSession('session_001');

      final session =
          await sessionDao.getSessionById('session_001');

      expect(deleted, 1);
      expect(session, isNull);
    });

    test('Prevents duplicate session IDs', () async {
      await sessionDao.insertSession('session_001');

      expect(
        () => sessionDao.insertSession('session_001'),
        throwsA(anything),
      );
    });
  });
}
