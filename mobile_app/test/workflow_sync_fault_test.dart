import 'dart:async';

import 'package:flutter_test/flutter_test.dart';
import 'package:mobile_app/services/session_service.dart';
import 'package:mobile_app/services/websocket/websocket_message.dart';
import 'package:mobile_app/services/workflow_controller.dart';

class _FakeSessionService extends SessionService {
  final StreamController<WebSocketMessage> _controller =
      StreamController<WebSocketMessage>.broadcast();
  final List<Map<String, dynamic>> sentEvents = <Map<String, dynamic>>[];
  int _counter = 0;

  @override
  Stream<WebSocketMessage> get messages => _controller.stream;

  @override
  bool get isSessionReady => true;

  @override
  String? get sessionId => 'sess_sync_1';

  @override
  Future<void> connectAndStartSession() async {}

  @override
  String sendEvent(String event, Map<String, dynamic> data) {
    _counter++;
    final reqId = 'req_$_counter';
    sentEvents.add(<String, dynamic>{
      'event': event,
      'request_id': reqId,
      'data': data,
    });
    return reqId;
  }

  void emit(String event, String requestId, Map<String, dynamic> data) {
    _controller.add(
      WebSocketMessage(
        event: event,
        sessionId: 'sess_sync_1',
        requestId: requestId,
        data: data,
      ),
    );
  }
}

void main() {
  test('WorkflowController reconciles state and accepts authoritative workflow.state_result', () async {
    final session = _FakeSessionService();
    final controller = WorkflowController(sessionService: session);
    controller.setAuthToken('tok_123');

    session.emit('session.ready', 'init', <String, dynamic>{'revision': 0});
    await Future<void>.delayed(Duration.zero);

    // Simulate Section A conflict question active on mobile
    unawaited(controller.executeActiveSection());
    await Future<void>.delayed(Duration.zero);
    final reqExec = session.sentEvents.last['request_id'] as String;
    session.emit('section.execute_result', reqExec, <String, dynamic>{
      'success': true,
      'workflow_state': 'WAIT_FOR_MISSING_INFORMATION',
      'workflow_seq': 1,
      'section_title': 'Section A: Personal Information',
      'portal_message': 'Which father name is correct?',
      'pending_question': <String, dynamic>{
        'question_id': 'q_conflict_fatherName',
        'field_key': 'fatherName',
        'label': "Father's Name",
        'type': 'text',
        'quick_replies': <String>['Ramesh Sharma', 'RAMESA SHARMA'],
      },
      'fields': <Map<String, dynamic>>[],
      'filled_fields': <String>[],
      'missing_fields': <String>['fatherName'],
    });
    await Future<void>.delayed(Duration.zero);
    expect(controller.currentSectionTitle, 'Section A: Personal Information');
    expect(controller.pendingQuickReplies, <String>['Ramesh Sharma', 'RAMESA SHARMA']);

    // Now simulate authoritative workflow.state_result arriving (e.g. after timeout or reconnect)
    await controller.reconcileWorkflowState();
    final reqSync = session.sentEvents.last['request_id'] as String;
    session.emit('workflow.state_result', reqSync, <String, dynamic>{
      'success': true,
      'workflow_state': 'WAIT_FOR_MISSING_INFORMATION',
      'workflow_seq': 2,
      'section_title': 'Section B: Address and Contact Information',
      'portal_message': 'Could you please tell me your taluk / tehsil?',
      'pending_question': <String, dynamic>{
        'question_id': 'q_2_commTaluk',
        'field_key': 'commTaluk',
        'label': 'Taluk / Tehsil*',
        'type': 'text',
        'quick_replies': <String>[],
      },
      'fields': <Map<String, dynamic>>[],
      'filled_fields': <String>['commHouseNumber', 'commStreet'],
      'missing_fields': <String>['commTaluk'],
    });
    await Future<void>.delayed(Duration.zero);

    expect(controller.currentSectionTitle, 'Section B: Address and Contact Information');
    expect(controller.pendingQuestionId, 'q_2_commTaluk');
    expect(controller.pendingQuickReplies, isEmpty);

    // Stale out-of-order seq=1 must be ignored and must not revert Section B back to Section A
    session.emit('section.execute_result', 'old_req', <String, dynamic>{
      'success': true,
      'workflow_state': 'WAIT_FOR_MISSING_INFORMATION',
      'workflow_seq': 1,
      'section_title': 'Section A: Personal Information',
      'portal_message': 'Stale Section A message',
    });
    await Future<void>.delayed(Duration.zero);
    expect(controller.currentSectionTitle, 'Section B: Address and Contact Information');
    expect(controller.pendingQuestionId, 'q_2_commTaluk');
  });
}
