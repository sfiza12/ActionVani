class ApplicationDraft {
  ApplicationDraft._();

  static final ApplicationDraft instance = ApplicationDraft._();

  static const Map<String, String> defaultDetails = {
    'Applicant Name': 'Demo User',
    'District': 'Bengaluru Urban',
    'State': 'Karnataka',
    'Application Type': 'Income Certificate',
    'Purpose': 'Education',
  };

  final Map<String, String> details = Map.from(defaultDetails);

  bool hasActiveDraft = false;

  void updateDetail(String label, String value) {
    details[label] = value;
    hasActiveDraft = true;
  }

  void startNewDraft() {
    details
      ..clear()
      ..addAll(defaultDetails);

    hasActiveDraft = true;
  }

  void clearDraft() {
    details
      ..clear()
      ..addAll(defaultDetails);

    hasActiveDraft = false;
  }

  bool get isEmpty => details.isEmpty;
}
