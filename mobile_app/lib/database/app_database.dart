
import 'package:drift/drift.dart';
import 'package:drift_flutter/drift_flutter.dart';

import 'sessions.dart';

part 'app_database.g.dart';

@DriftDatabase(tables: [Sessions])
class AppDatabase extends _$AppDatabase {
  AppDatabase([QueryExecutor? executor])
    : super(
        executor ?? driftDatabase(name: 'action_vani'),
      );

  @override
  int get schemaVersion => 1;
}
