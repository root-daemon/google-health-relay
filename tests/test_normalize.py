import os
import tempfile

os.environ.setdefault("DATA_DIR", tempfile.mkdtemp())
os.environ.setdefault("TZ_OFFSET_MIN", "330")

import health_relay as r  # noqa: E402


def test_norm_converts_api_values():
    out = r.norm({
        "interval": {"startTime": "2026-12-15T14:10:00Z", "startUtcOffset": "19800s",
                     "civilStartTime": {"date": {"year": 2026, "month": 12, "day": 15}}},
        "count": "42", "activeDuration": "985s", "date": {"year": 2026, "month": 12, "day": 1},
    })
    assert out == {"interval": {"startTime": "2026-12-15T19:40:00+05:30"},
                   "count": 42, "activeDuration": 985, "date": "2026-12-01"}


def test_record_drops_resource_name_and_flattens():
    dp = {"name": "users/123/dataTypes/steps/dataPoints/9",
          "dataSource": {"platform": "FITBIT"},
          "steps": {"interval": {"startTime": "2026-12-15T18:45:00Z", "endTime": "2026-12-15T18:46:00Z"},
                    "count": "7"}}
    day, rec = r.record("steps", dp)
    assert day == "2026-12-16"  # 00:15 IST
    assert rec == {"start": "2026-12-16T00:15:00+05:30", "end": "2026-12-16T00:16:00+05:30",
                   "count": 7, "source": {"platform": "FITBIT"}}
    assert "name" not in rec


def test_sample_time_becomes_time():
    dp = {"heartRateVariability": {"sampleTime": {"physicalTime": "2026-12-13T06:40:00Z", "utcOffset": "19800s"},
                                   "rootMeanSquareOfSuccessiveDifferencesMilliseconds": 90.7}}
    day, rec = r.record("heart-rate-variability", dp)
    assert day == "2026-12-13" and rec["time"] == "2026-12-13T12:10:00+05:30"
