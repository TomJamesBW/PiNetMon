"""Isolated adapter for the original standalone regression script."""
from _script_runner import load_script_tests


def load_tests(loader, tests, pattern):
    return load_script_tests(__file__)


def main():
    """Offline view-switch regression checks using the documentation's synthetic fixtures."""
    import os
    import runpy
    import sys
    import tempfile
    from types import SimpleNamespace
    from unittest.mock import patch

    os.environ["SDL_VIDEODRIVER"] = "dummy"
    sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
    import pygame
    from netmon import netutil as N
    from netmon.screens.resultviews import ResultViews, result_data

    FIELDS = {
        "portinfo": ["scan"], "dhcp": ["test"], "portscan": ["scan"], "netscan": ["scan"],
        "dns": ["dns_results"], "ping": ["rtts", "history", "max_seq", "recv"],
        "speed": ["task", "mode"], "wifi": ["state", "wif", "wifs", "caps", "lk", "radio"],
        "capture": ["cap", "drive", "mount", "expr"], "capture_results": ["res", "shown"], "diagnostics": ["job"]}
    seen = set()

    with tempfile.TemporaryDirectory() as directory, patch.object(sys, "argv", ["make_screenshots.py", directory]):
        context = runpy.run_path('tools/make_screenshots.py')
        main_globals = context['main'].__globals__
        original_snap = main_globals['snap']

        def check(app, name, title, **_options):
            original_snap(app, name, title)
            source = app.stack[-1]
            if not isinstance(source, ResultViews):
                return
            for size in ((480, 320), (320, 480)):
                other_app = context['new_app'](size)
                if source.result_kind == "capture_results":
                    with patch.object(type(source), '_work', lambda self: None):
                        fresh = type(source)(other_app, source.path)
                    fresh.packet_job = SimpleNamespace(lines=[("Decoded packet fixture", None)], running=False, version=1)
                else:
                    if hasattr(source,"test_iface"):
                        fresh = type(source)(other_app,source.test_iface,source.adapter,source.profile,source.metadata,source.destination)
                    else:
                        fresh = type(source)(other_app)
                for field in FIELDS[source.result_kind]:
                    setattr(fresh, field, getattr(source, field))
                if hasattr(source, 'log'):
                    fresh.log.set_lines(source.log.src)
                if source.result_kind in ('netscan', 'wifi'):
                    fresh.list.set_items(source.list.items)
                other_app.stack = [fresh]  # avoid on_enter: this test never starts a network operation
                fresh.refresh_result_views()
                other_app.render()
                assert fresh.result_graph.rect.h > 30, (name, size, fresh.result_graph.rect)
                assert fresh.b_view.rect.bottom <= fresh.result_graph.rect.y
                assert fresh.result_graph.rect.bottom <= size[1]
                pointers = {key: getattr(fresh, key, None) for key in ('scan', 'test', 'job', 'task', 'cap')
                            if not callable(getattr(fresh, key, None))}
                graph = fresh.result_source if source.result_kind in ('netscan', 'wifi') else fresh.result_graph
                graph.offset = min(35, graph.max_offset())
                offset = graph.offset
                x, y = fresh.b_view.rect.center
                with patch.object(N, 'ThreadJob', side_effect=AssertionError('View switch started a job')):
                    other_app.handle(('down', x, y, x, y)); other_app.handle(('up', x, y, x, y))
                    assert fresh.raw_view and fresh.result_raw.visible
                    assert not graph.visible
                    assert fresh.result_raw.src, (name, 'raw data missing')
                    fresh.result_raw.top = min(2, fresh.result_raw.max_top())
                    raw_top = fresh.result_raw.top
                    other_app.render()
                    other_app.handle(('down', x, y, x, y)); other_app.handle(('up', x, y, x, y))
                    if fresh.result_kind == 'ping':
                        assert fresh.chart_view and not graph.visible and not fresh.result_raw.visible
                        other_app.render()
                        x, y = fresh.b_view.rect.center
                        other_app.handle(('down', x, y, x, y)); other_app.handle(('up', x, y, x, y))
                    assert not fresh.raw_view and graph.visible
                    assert graph.offset == offset
                    assert fresh.result_raw.top == raw_top
                assert all(getattr(fresh, key, None) is value for key, value in pointers.items())
                # New background state must still reach both views.
                if fresh.result_kind == 'ping':
                    fresh.on_line('64 bytes from 192.0.2.1: icmp_seq=20 ttl=64 time=4.2 ms')
                    fresh._result_refresh_at = 0
                    fresh.update()
                    assert any('4.20' in row['value'] for row in fresh.result_graph.items)
                if fresh.result_kind == 'capture_results':
                    rows, raw = result_data(fresh)
                    assert any('PROTOCOL' in row['title'] for row in rows)
                    assert 'Decoded packet fixture' in raw
                pygame.image.save(other_app.display.frame, os.path.join(directory, name + '-' + str(size[0]) + '.png'))
                seen.add((fresh.result_kind, size))
        main_globals['snap'] = check
        context['main']()

    assert {kind for kind, _ in seen} == set(FIELDS), seen

    # Saved-capture RAW starts one local, bounded file decoder, never another capture.
    def synchronous_job(fn):
        job = SimpleNamespace(lines=[], running=False)
        job.emit = lambda line, colour=None: job.lines.append((line, colour))
        fn(job)
        return job

    saved = SimpleNamespace(path='/tmp/fixture.pcap')
    with patch.object(N, 'ThreadJob', side_effect=synchronous_job) as launch, \
         patch.object(N, 'sh', return_value=(0, 'decoded packet')) as command:
        ResultViews.ensure_packet_output(saved)
        ResultViews.ensure_packet_output(saved)
        launch.assert_called_once()
        command.assert_called_once_with(['tcpdump', '-n', '-tttt', '-v', '-r', '/tmp/fixture.pcap', '-c', '1000'], 20)
        assert any('decoded packet' in line for line, _ in saved.packet_job.lines)
    print('Graphical/RAW: all 11 screen types in both orientations passed; no jobs restarted.')


if __name__ == "__main__":
    main()
