/// Local defense-in-depth checks for workflow and connectivity-test input.
///
/// These patterns recognize known labels and credential formats. They cannot
/// reliably identify arbitrary unlabelled personal information or secrets.
class SensitiveInput {
  SensitiveInput._();

  static const Set<String> _restrictedKeyTokens = <String>{
    'auth',
    'authorization',
    'bearer',
    'captcha',
    'cookie',
    'cookies',
    'credential',
    'credentials',
    'csrf',
    'hcaptcha',
    'mfa',
    'mpin',
    'oauth',
    'otp',
    'passcode',
    'passphrase',
    'password',
    'passwd',
    'pin',
    'pwd',
    'recaptcha',
    'secret',
    'token',
    'totp',
    'xsrf',
    'aadhaar',
    'aadhar',
    'ifsc',
    'pan',
    'passport',
    'uid',
  };

  static const Set<String> _restrictedKeyCompounds = <String>{
    'accesskey',
    'accesssecret',
    'apikey',
    'authcookie',
    'clientkey',
    'clientsecret',
    'cookieheader',
    'privatekey',
    'refreshkey',
    'sessioncookie',
    'sessionid',
    'sessionkey',
    'sessionsecret',
    'sessiontoken',
    'setcookie',
    'accountnumber',
    'accountno',
    'accountnum',
    'acctno',
    'acctnumber',
    'bankaccount',
    'bankaccountno',
    'bankaccountnumber',
    'bankacno',
    'bankdetails',
    'bankdetail',
    'bankifsc',
    'drivinglicence',
    'drivinglicense',
    'nationalid',
    'rationcard',
    'socialsecuritynumber',
    'voterid',
  };

  static final List<RegExp> _restrictedValuePatterns = <RegExp>[
    RegExp(
      r'(?:authorization\s*[:=]\s*)?(?:bearer|basic)\s+[A-Za-z0-9._~+/=-]{8,}',
      caseSensitive: false,
    ),
    RegExp(
      r'\b(?:password|passcode|passphrase|pin|mpin|otp|one[- ]time\s+(?:password|code)|verification\s+code|captcha(?:\s+response)?|cookie|set-cookie|session\s+(?:id|key|token|secret)|access\s+token|api\s+key|client\s+secret|auth(?:entication)?\s+token|secret|token)\s*[:=]\s*\S+',
      caseSensitive: false,
    ),
    RegExp(r'\beyJ[A-Za-z0-9_-]{7,}\.[A-Za-z0-9_-]{7,}\.[A-Za-z0-9_-]{7,}\b'),
    RegExp(r'-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----'),
    RegExp(
      r'\b(?:sk-[A-Za-z0-9_-]{16,}|gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|xox[baprs]-[A-Za-z0-9-]{16,}|AKIA[0-9A-Z]{16})\b',
    ),
    RegExp(r'\b(?:set-cookie|cookie)\s*:\s*[^\r\n]+', caseSensitive: false),
    RegExp(
      r'\b(?:aadhaar|aadhar)(?:\s+(?:number|no\.?|id))?\s*(?:[:=#]|\bis\b|\s+)\s*[0-9x*][0-9x* -]{6,}[0-9x*]\b',
      caseSensitive: false,
    ),
    RegExp(
      r'\bpan(?:\s+(?:number|no\.?))?\s*(?:[:=#]|\bis\b|\s+)\s*[a-z]{5}[0-9]{4}[a-z]\b',
      caseSensitive: false,
    ),
    RegExp(
      r'\bifsc(?:\s+(?:code|number|no\.?))?\s*(?:[:=#]|\bis\b|\s+)\s*[a-z]{4}0[a-z0-9]{6}\b',
      caseSensitive: false,
    ),
    RegExp(
      r'\bpassport(?:\s+(?:number|no\.?))?\s*(?:[:=#]|\bis\b|\s+)\s*[a-z][0-9]{6,8}\b',
      caseSensitive: false,
    ),
    RegExp(
      r'\b(?:driving\s+licen[cs]e|voter\s+id)(?:\s+(?:number|no\.?))?\s*(?:[:=#]|\bis\b|\s+)\s*[a-z0-9-]{6,}\b',
      caseSensitive: false,
    ),
  ];

  // A labeled banking/account identifier is treated as sensitive when it carries
  // an actual numeric or masked identifier value, not when asking a question
  // or referring to the field/section in prose.
  static final RegExp _restrictedIdentifierContext = RegExp(
    r'\b(?:bank[\s_-]+(?:account|details?)|account[\s_-]+(?:number|no\.?|num|#))\s*(?:[:=#]|\bis\b|\s+)\s*(?:[0-9x*][0-9x* -]{3,}[0-9x*]|[a-z0-9_-]*[0-9]{4,}[a-z0-9_-]*)\b',
    caseSensitive: false,
  );

  static String normalizeIdentifier(String value) {
    final camelSplit = value.trim().replaceAllMapped(
      RegExp(r'([a-z0-9])([A-Z])'),
      (match) => '${match.group(1)}_${match.group(2)}',
    );
    return camelSplit
        .toLowerCase()
        .replaceAll(RegExp(r'[^a-z0-9]+'), '_')
        .replaceAll(RegExp(r'^_+|_+$'), '');
  }

  static bool isSensitiveKey(String key) {
    final normalized = normalizeIdentifier(key);
    if (normalized.isEmpty) return false;
    final tokens = normalized.split('_').toSet();
    final compact = normalized.replaceAll('_', '');
    if (tokens.intersection(_restrictedKeyTokens).isNotEmpty ||
        _restrictedKeyCompounds.contains(compact)) {
      return true;
    }
    if (tokens.contains('session') &&
        tokens.intersection(const {
          'id',
          'key',
          'secret',
          'token',
          'cookie',
        }).isNotEmpty) {
      return true;
    }
    if (tokens.contains('verification') &&
        tokens.intersection(const {'code', 'number', 'token'}).isNotEmpty) {
      return true;
    }
    return (tokens.contains('api') && tokens.contains('key')) ||
        (tokens.contains('client') && tokens.contains('key')) ||
        (tokens.contains('bank') &&
            tokens.intersection(const {
              'account',
              'details',
              'detail',
              'ifsc',
            }).isNotEmpty) ||
        (tokens.contains('account') &&
            tokens.intersection(const {
              'number',
              'no',
              'num',
              'id',
              'iban',
              'routing',
            }).isNotEmpty) ||
        (tokens.contains('acct') &&
            tokens.intersection(const {'number', 'no'}).isNotEmpty) ||
        (tokens.contains('bank') &&
            tokens.contains('ac') &&
            tokens.contains('no'));
  }

  static bool containsSensitiveValue(String value) =>
      _restrictedValuePatterns.any((pattern) => pattern.hasMatch(value));

  static const String redactedDisplayText =
      'This message was hidden because it may contain sensitive information.';

  /// Keeps useful safe text and replaces text matching known sensitive patterns.
  static String sanitizeDisplayText(String? value, {String fallback = ''}) {
    final candidate = value?.trim();
    if (candidate == null || candidate.isEmpty) return fallback;
    return containsSensitiveInput(candidate) ? redactedDisplayText : candidate;
  }

  /// Checks for known sensitive keys, labeled identifiers, and credential
  /// formats. It cannot identify arbitrary unlabelled personal data.
  static bool containsSensitiveInput(String input) {
    if (containsSensitiveValue(input) ||
        _restrictedIdentifierContext.hasMatch(input)) {
      return true;
    }
    for (final part in input.split(RegExp(r'[,;\n]+'))) {
      final separator = part.indexOf(RegExp(r'[:=]'));
      if (separator <= 0) continue;
      final key = part.substring(0, separator).trim();
      final value = part.substring(separator + 1).trim();
      if (isSensitiveKey(key) || containsSensitiveValue(value)) return true;
    }
    return false;
  }

  static const Set<String> _conversationalPrefixKeys = <String>{
    'correction',
    'note',
    'update',
    'reply',
    'answer',
    'actually',
  };

  static ({Map<String, dynamic> fields, bool hasSensitiveData})
  parseAndSanitizeText(String input) {
    final result = <String, dynamic>{};
    var hasSensitive = containsSensitiveInput(input);
    final parts = input.split(RegExp(r'[,;\n]+'));
    for (final rawPart in parts) {
      final separator = rawPart.indexOf(':');
      if (separator <= 0) continue;
      final rawKey = rawPart.substring(0, separator).trim();
      final value = rawPart.substring(separator + 1).trim();
      if (rawKey.isEmpty || value.isEmpty) continue;
      if (isSensitiveKey(rawKey) || containsSensitiveInput(value)) {
        hasSensitive = true;
        continue;
      }
      final normalizedKey = normalizeIdentifier(rawKey);
      if (normalizedKey.isNotEmpty &&
          !_conversationalPrefixKeys.contains(normalizedKey)) {
        result[normalizedKey] = value;
      }
    }
    return (fields: result, hasSensitiveData: hasSensitive);
  }
}
