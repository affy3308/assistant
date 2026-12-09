import 'dart:io';
import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_foreground_task/flutter_foreground_task.dart';
import 'package:path_provider/path_provider.dart';
import 'package:record/record.dart';
import 'package:url_launcher/url_launcher.dart';

// TODO: адрес вашего сервера с backend
const String kBackendUrl = 'http://161.104.30.173:8010';

void main() {
  // foreground service, чтобы запись не прерывалась при погасшем экране
  FlutterForegroundTask.init(
    androidNotificationOptions: AndroidNotificationOptions(
      channelId: 'recording_channel',
      channelName: 'Запись встречи',
      channelDescription: 'Показывается во время записи встречи',
      channelImportance: NotificationChannelImportance.LOW,
      priority: NotificationPriority.LOW,
    ),
    iosNotificationOptions: const IOSNotificationOptions(),
    foregroundTaskOptions: ForegroundTaskOptions(
      eventAction: ForegroundTaskEventAction.repeat(5000),
      autoRunOnBoot: false,
      allowWakeLock: true,
      allowWifiLock: false,
    ),
  );
  runApp(const MeetingApp());
}

class MeetingApp extends StatelessWidget {
  const MeetingApp({super.key});
  @override
  Widget build(BuildContext context) => MaterialApp(
        title: 'Meeting Assistant',
        theme: ThemeData(colorSchemeSeed: Colors.indigo, useMaterial3: true),
        home: const MeetingPage(),
      );
}

class Segment {
  final String speaker, text;
  final double start;
  Segment(this.speaker, this.text, this.start);
}

class MeetingPage extends StatefulWidget {
  const MeetingPage({super.key});
  @override
  State<MeetingPage> createState() => _MeetingPageState();
}

class _MeetingPageState extends State<MeetingPage> {
  final _recorder = AudioRecorder();
  final _dio = Dio(BaseOptions(
      baseUrl: kBackendUrl,
      connectTimeout: const Duration(seconds: 15),
      receiveTimeout: const Duration(minutes: 10)));

  bool _recording = false;
  bool _cmdRecording = false;
  bool _busy = false;
  String _status = 'Готов к записи';
  String? _audioPath;
  String? _recordedAt;
  List<Segment> _segments = [];
  String _summary = '';
  String? _docUrl;

  Future<void> _openLink() async {
    final u = _docUrl;
    if (u == null) return;
    await launchUrl(Uri.parse(u), mode: LaunchMode.externalApplication);
  }

  // Фоновая служба держит микрофон активным при свёрнутом приложении
  // и погасшем экране; без неё Android глушит запись.
  Future<void> _startFgService() async {
    try {
      await FlutterForegroundTask.requestNotificationPermission();
      await FlutterForegroundTask.startService(
        serviceTypes: [ForegroundServiceTypes.microphone],
        notificationTitle: 'Идёт запись встречи',
        notificationText: 'Микрофон активен. Нажмите, чтобы вернуться.',
      );
    } catch (_) {/* служба не критична — запись и так пойдёт */}
  }

  Future<void> _stopFgService() async {
    try {
      await FlutterForegroundTask.stopService();
    } catch (_) {}
  }

  Future<void> _toggleRecord() async {
    if (_recording) {
      final path = await _recorder.stop();
      await _stopFgService();
      setState(() {
        _recording = false;
        _audioPath = path;
        _status = 'Запись сохранена. Нажмите «Обработать».';
      });
      return;
    }
    if (!await _recorder.hasPermission()) {
      setState(() => _status = 'Нет доступа к микрофону');
      return;
    }
    final dir = await getApplicationDocumentsDirectory();
    final path =
        '${dir.path}/meeting_${DateTime.now().millisecondsSinceEpoch}.m4a';
    await _startFgService();
    await _recorder.start(
        const RecordConfig(encoder: AudioEncoder.aacLc, sampleRate: 16000),
        path: path);
    setState(() {
      _recording = true;
      _segments = [];
      _summary = '';
      _docUrl = null;
      _recordedAt = DateTime.now().toString().substring(0, 16);
      _status = 'Идёт запись…';
    });
  }

  Future<void> _toggleCommand() async {
    if (_cmdRecording) {
      final path = await _recorder.stop();
      setState(() {
        _cmdRecording = false;
        _busy = true;
        _status = 'Выполняю команду…';
      });
      try {
        final form = FormData.fromMap({
          'file':
              await MultipartFile.fromFile(path!, filename: 'command.m4a'),
        });
        final r = await _dio.post('/command', data: form);
        final result = '${r.data['result']}';
        final m = RegExp(r'https://\S+').firstMatch(result);
        setState(() {
          _status = 'Услышал: «${r.data['heard']}» → $result';
          if (m != null) _docUrl = m.group(0);
        });
      } catch (e) {
        setState(() => _status = 'Ошибка команды: $e');
      } finally {
        setState(() => _busy = false);
      }
      return;
    }
    if (!await _recorder.hasPermission()) {
      setState(() => _status = 'Нет доступа к микрофону');
      return;
    }
    final dir = await getApplicationDocumentsDirectory();
    final path =
        '${dir.path}/cmd_${DateTime.now().millisecondsSinceEpoch}.m4a';
    await _recorder.start(
        const RecordConfig(encoder: AudioEncoder.aacLc, sampleRate: 16000),
        path: path);
    setState(() {
      _cmdRecording = true;
      _status = 'Говорите команду… (ещё раз — стоп)';
    });
  }

  String get _transcript =>
      _segments.map((s) => '${s.speaker}: ${s.text}').join('\n');

  Future<void> _process() async {
    if (_audioPath == null) return;
    setState(() {
      _busy = true;
      _status = 'Распознаю речь и спикеров…';
    });
    try {
      final form = FormData.fromMap({
        'file': await MultipartFile.fromFile(_audioPath!, filename: 'meeting.m4a'),
      });
      final r = await _dio.post('/transcribe', data: form);
      setState(() {
        _segments = [
          for (final s in r.data['segments'])
            Segment(s['speaker'], s['text'], (s['start'] as num).toDouble())
        ];
        _status = 'Транскрипт готов';
      });
      File(_audioPath!).delete(); // запись удаляем, чтобы не занимала место
    } catch (e) {
      setState(() => _status = 'Ошибка транскрибации: $e');
    } finally {
      setState(() => _busy = false);
    }
  }

  Future<void> _summarize() async {
    setState(() {
      _busy = true;
      _status = 'Генерирую саммари…';
    });
    try {
      final r = await _dio.post('/summarize',
          data: {'transcript': _transcript, 'recorded_at': _recordedAt});
      setState(() {
        _summary = r.data['summary'];
        _status = 'Саммари готово';
      });
    } catch (e) {
      setState(() => _status = 'Ошибка саммари: $e');
    } finally {
      setState(() => _busy = false);
    }
  }

  Future<void> _makeDoc() async {
    setState(() {
      _busy = true;
      _status = 'Создаю Google Документ…';
    });
    try {
      final r = await _dio.post('/report', data: {
        'title': 'Отчёт о встрече ${_recordedAt ?? ''}',
        'body': _summary,
      });
      setState(() {
        _docUrl = r.data['url'];
        _status = 'Документ готов — ссылка ниже';
      });
    } catch (e) {
      setState(() => _status = 'Ошибка создания документа: $e');
    } finally {
      setState(() => _busy = false);
    }
  }

  Future<void> _sendEmail() async {
    final toCtrl = TextEditingController();
    final subjCtrl = TextEditingController(
        text: 'Итоги встречи ${DateTime.now().toString().substring(0, 16)}');
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('Отправить отчёт'),
        content: Column(mainAxisSize: MainAxisSize.min, children: [
          TextField(
              controller: toCtrl,
              decoration: const InputDecoration(
                  labelText: 'Получатели (через запятую)')),
          TextField(
              controller: subjCtrl,
              decoration: const InputDecoration(labelText: 'Тема')),
        ]),
        actions: [
          TextButton(
              onPressed: () => Navigator.pop(ctx, false),
              child: const Text('Отмена')),
          FilledButton(
              onPressed: () => Navigator.pop(ctx, true),
              child: const Text('Отправить')),
        ],
      ),
    );
    if (ok != true) return;
    setState(() {
      _busy = true;
      _status = 'Отправляю письмо…';
    });
    try {
      final to = toCtrl.text.split(',').map((e) => e.trim()).toList();
      await _dio.post('/email', data: {
        'to': to,
        'subject': subjCtrl.text,
        'body': '$_summary\n\n---\nТранскрипт:\n$_transcript',
      });
      setState(() => _status = 'Письмо отправлено');
    } catch (e) {
      setState(() => _status = 'Ошибка отправки: $e');
    } finally {
      setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(title: const Text('Meeting Assistant')),
      body: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(children: [
          Row(mainAxisAlignment: MainAxisAlignment.center, children: [
            FloatingActionButton.large(
              onPressed: _busy ? null : _toggleRecord,
              backgroundColor: _recording ? Colors.red : null,
              child: Icon(_recording ? Icons.stop : Icons.mic),
            ),
            const SizedBox(width: 16),
            FilledButton.icon(
              onPressed:
                  (_busy || _recording || _audioPath == null) ? null : _process,
              icon: const Icon(Icons.psychology),
              label: const Text('Обработать'),
            ),
            const SizedBox(width: 16),
            FloatingActionButton(
              heroTag: 'cmd',
              onPressed: (_busy || _recording) ? null : _toggleCommand,
              backgroundColor: _cmdRecording ? Colors.red : Colors.amber,
              child: Icon(_cmdRecording ? Icons.stop : Icons.record_voice_over),
            ),
          ]),
          const SizedBox(height: 8),
          Text(_status, style: Theme.of(context).textTheme.bodySmall),
          if (_docUrl != null)
            Card(
              color: Colors.indigo.shade50,
              child: InkWell(
                onTap: _openLink,
                child: Padding(
                  padding: const EdgeInsets.all(12),
                  child: Row(children: [
                    Icon(Icons.open_in_new,
                        color: Colors.indigo.shade700, size: 20),
                    const SizedBox(width: 8),
                    Expanded(
                      child: Text(
                        _docUrl!,
                        style: TextStyle(
                            color: Colors.indigo.shade700,
                            decoration: TextDecoration.underline),
                        maxLines: 2,
                        overflow: TextOverflow.ellipsis,
                      ),
                    ),
                  ]),
                ),
              ),
            ),
          if (_busy) const LinearProgressIndicator(),
          const SizedBox(height: 8),
          if (_segments.isNotEmpty)
            Row(children: [
              Expanded(
                child: OutlinedButton.icon(
                  onPressed: _busy ? null : _summarize,
                  icon: const Icon(Icons.summarize),
                  label: const Text('Саммари'),
                ),
              ),
              const SizedBox(width: 8),
              Expanded(
                child: OutlinedButton.icon(
                  onPressed: (_busy || _summary.isEmpty) ? null : _sendEmail,
                  icon: const Icon(Icons.send),
                  label: const Text('Письмо'),
                ),
              ),
              const SizedBox(width: 8),
              Expanded(
                child: OutlinedButton.icon(
                  onPressed: (_busy || _summary.isEmpty) ? null : _makeDoc,
                  icon: const Icon(Icons.description),
                  label: const Text('Документ'),
                ),
              ),
            ]),
          Expanded(
            child: ListView(children: [
              if (_summary.isNotEmpty)
                Card(
                  child: Padding(
                    padding: const EdgeInsets.all(12),
                    child: SelectableText(_summary),
                  ),
                ),
              for (final s in _segments)
                ListTile(
                  dense: true,
                  leading: CircleAvatar(
                      radius: 14,
                      child: Text(s.speaker.replaceAll('SPEAKER_', ''))),
                  title: Text(s.text),
                  subtitle: Text('${s.start.toStringAsFixed(0)} c'),
                ),
            ]),
          ),
        ]),
      ),
    );
  }

  @override
  void dispose() {
    _recorder.dispose();
    super.dispose();
  }
}
