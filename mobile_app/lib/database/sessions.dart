
import 'package:drift/drift.dart';

class Sessions extends Table {
  IntColumn get id => integer().autoIncrement()();

  TextColumn get sessionId => text().unique()();

  DateTimeColumn get createdAt =>
      dateTime().withDefault(currentDateAndTime)();

  TextColumn get status =>
      text().withDefault(const Constant('active'))();

  DateTimeColumn get updatedAt =>
      dateTime().withDefault(currentDateAndTime)();
}
