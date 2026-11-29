"""Exercise real event persistence with simulated observations in an isolated DB."""
import asyncio
import copy
import json
import pathlib
import sys
import tempfile
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'app'))
import main


async def exercise():
    original = json.loads((pathlib.Path(__file__).parent / 'healthy-snapshot.json').read_text())['snapshot']
    with tempfile.TemporaryDirectory(prefix='occ-events-') as directory:
        main.DATA = pathlib.Path(directory)
        main.METRICS = pathlib.Path(directory) / 'snapshot.json'
        original['collected_at'] = time.time()
        original['validation']['mtime'] = time.time()
        main.METRICS.write_text(json.dumps(original))
        await main.startup()
        await asyncio.sleep(.1)
        assert main.CURRENT['state'] == 'ok'
        stopped = copy.deepcopy(original)
        stopped['services']['osint-tor-gateway.service']['ActiveState'] = 'inactive'
        main.METRICS.write_text(json.dumps(stopped))
        await asyncio.sleep(5.2)
        assert main.CURRENT['state'] == 'critical'
        with main.database() as connection:
            assert connection.execute("SELECT COUNT(*) FROM events WHERE kind='tor' AND severity='critical'").fetchone()[0] == 1
        main.METRICS.unlink()
        await asyncio.sleep(5.2)
        assert main.CURRENT['state'] == 'unknown'
        with main.database() as connection:
            assert connection.execute("SELECT COUNT(*) FROM events WHERE kind='metrics' AND severity='unknown'").fetchone()[0] == 1
        await main.shutdown()
        # Reopening the database after monitor shutdown proves events survive it.
        with main.database() as connection:
            count = connection.execute('SELECT COUNT(*) FROM events').fetchone()[0]
        assert count >= 3
        print(json.dumps({'tor_stopped_alert': 'PASS', 'unavailable_metrics': 'PASS', 'persistent_history': 'PASS', 'events': count}))


asyncio.run(exercise())
