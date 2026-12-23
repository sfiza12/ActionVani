
import 'package:drift/drift.dart';

import 'app_database.dart';

class SessionDao {
  final AppDatabase _database;

  SessionDao(this._database);

  // Insert a new session into the database.
  Future<int> insertSession(
    String sessionId, {
    String status = 'active',
  }) {
    return _database.into(_database.sessions).insert(
      SessionsCompanion.insert(
        sessionId: sessionId,
        status: Value(status),
      ),
    );
  }

  // Retrieve all sessions, newest first.
  Future<List<Session>> getAllSessions() {
    return (_database.select(_database.sessions)
          ..orderBy([
            (session) => OrderingTerm.desc(session.createdAt),
          ]))
        .get();
  }

  // Retrieve one session using its backend session ID.
  Future<Session?> getSessionById(String sessionId) {
    return (_database.select(_database.sessions)
          ..where(
            (session) => session.sessionId.equals(sessionId),
          ))
        .getSingleOrNull();
  }

  // Update the status and last-updated timestamp.
  Future<bool> updateSessionStatus(
    String sessionId,
    String newStatus,
  ) async {
    final updatedRows =
        await (_database.update(_database.sessions)
              ..where(
                (session) => session.sessionId.equals(sessionId),
              ))
            .write(
      SessionsCompanion(
        status: Value(newStatus),
        updatedAt: Value(DateTime.now()),
      ),
    );

    return updatedRows > 0;
  }

  // Delete a session record by its backend session ID.
  Future<int> deleteSession(String sessionId) {
    return (_database.delete(_database.sessions)
          ..where(
            (session) => session.sessionId.equals(sessionId),
          ))
        .go();
  }
}
