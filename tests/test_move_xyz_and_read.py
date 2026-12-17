import csv
import io
import json
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from laser_hardware import SimulatedAxis, Stage
from tests.move_xyz_and_read import save_measurements, scan_xyz


SCAN_OPTIONS = dict(x_start_um=0, x_breadth_um=0, y_start_um=0, y_breadth_um=0,
                    z_start_um=0, z_breadth_um=2)


class ScanPersistenceTests(unittest.TestCase):
    def test_export_clips_intensities_and_preserves_raw_voltages(self):
        voltages = [-0.123456789, 0.5, 1.234567891]
        adc = Mock()
        adc.measure.side_effect = voltages
        with TemporaryDirectory() as directory, redirect_stdout(io.StringIO()) as output:
            raw_path = Path(directory) / 'scan.csv'
            with Stage(SimulatedAxis(), SimulatedAxis(), SimulatedAxis()) as stage:
                initial_position = dict(x=5, y=6, z=7)
                stage.stage_move_absolute(**initial_position)
                with raw_path.open('w', encoding='utf-8', newline='') as raw_csv:
                    measurements = scan_xyz(stage, adc, raw_csv=raw_csv, **SCAN_OPTIONS)
                self.assertEqual(stage.position(), initial_position)

            json_path = save_measurements(measurements, directory)
            document = json.loads(json_path.read_text(encoding='utf-8'))
            self.assertEqual([point[3] for point in document['points']], [0, 128, 255])
            self.assertEqual([voltage for _, voltage in measurements], voltages)
            with raw_path.open(encoding='utf-8', newline='') as raw_csv:
                self.assertEqual([float(row['voltage_v']) for row in csv.DictReader(raw_csv)],
                                 voltages)
            self.assertIn('JSON intensity clipped for 2 readings', output.getvalue())

    def test_return_failure_leaves_all_completed_readings_on_disk(self):
        adc = Mock()
        adc.measure.return_value = 0.5
        initial_position = dict(x=5, y=6, z=7)
        with TemporaryDirectory() as directory, redirect_stdout(io.StringIO()):
            raw_path = Path(directory) / 'scan.csv'
            with Stage(SimulatedAxis(), SimulatedAxis(), SimulatedAxis()) as stage:
                stage.stage_move_absolute(**initial_position)
                move = stage.stage_move_absolute

                def fail_on_return(**target):
                    if target == initial_position:
                        raise TimeoutError('Return move timed out')
                    move(**target)

                with patch.object(stage, 'stage_move_absolute', side_effect=fail_on_return):
                    with raw_path.open('w', encoding='utf-8', newline='') as raw_csv:
                        with self.assertRaisesRegex(RuntimeError, 'Acquired all 3 measurements'):
                            scan_xyz(stage, adc, raw_csv=raw_csv, **SCAN_OPTIONS)
                        with raw_path.open(encoding='utf-8', newline='') as saved_csv:
                            self.assertEqual(len(list(csv.DictReader(saved_csv))), 3)

    def test_interrupted_scan_leaves_completed_rows_readable(self):
        adc = Mock()
        adc.measure.side_effect = [0.123456789, KeyboardInterrupt()]
        with TemporaryDirectory() as directory, redirect_stdout(io.StringIO()):
            raw_path = Path(directory) / 'scan.csv'
            with Stage(SimulatedAxis(), SimulatedAxis(), SimulatedAxis()) as stage:
                stage.stage_move_absolute(z=3)
                with raw_path.open('w', encoding='utf-8', newline='') as raw_csv:
                    with self.assertRaises(KeyboardInterrupt):
                        scan_xyz(stage, adc, raw_csv=raw_csv, **SCAN_OPTIONS)
                    self.assertEqual(stage.position(), dict(x=0, y=0, z=1))
                    with raw_path.open(encoding='utf-8', newline='') as saved_csv:
                        self.assertEqual(list(csv.reader(saved_csv)), [
                            ['x_um', 'y_um', 'z_um', 'voltage_v'],
                            ['0.0', '0.0', '0.0', '0.123456789'],
                        ])
