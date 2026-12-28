#!/usr/bin/env python3
"""Run the full production AnyMotionDetector under a deterministic Android API fixture."""

import argparse
import subprocess
import tempfile
from pathlib import Path


SOURCE = Path("apex/jobscheduler/service/java/com/android/server/AnyMotionDetector.java")
STUBS = {
    "android/app/AlarmManager.java": '''
        public abstract class AlarmManager {
            public static final int ELAPSED_REALTIME_WAKEUP = 2;
            public interface OnAlarmListener { void onAlarm(); }
            public abstract void setExact(int type, long when, String tag,
                    OnAlarmListener listener, android.os.Handler handler);
            public abstract void cancel(OnAlarmListener listener);
        }
    ''',
    "android/annotation/Nullable.java": "public @interface Nullable {}",
    "com/android/internal/annotations/GuardedBy.java": '''
        public @interface GuardedBy { String value(); }
    ''',
    "android/hardware/Sensor.java": '''
        public class Sensor { public static final int TYPE_ACCELEROMETER = 1; }
    ''',
    "android/hardware/SensorEvent.java": '''
        public class SensorEvent {
            public final float[] values;
            public SensorEvent(float... values) { this.values = values; }
        }
    ''',
    "android/hardware/SensorEventListener.java": '''
        public interface SensorEventListener {
            void onSensorChanged(SensorEvent event);
            void onAccuracyChanged(Sensor sensor, int accuracy);
        }
    ''',
    "android/hardware/SensorManager.java": '''
        public abstract class SensorManager {
            public abstract Sensor getDefaultSensor(int type);
            public abstract boolean registerListener(SensorEventListener listener,
                    Sensor sensor, int period);
            public abstract void unregisterListener(SensorEventListener listener);
        }
    ''',
    "android/os/Handler.java": '''
        public abstract class Handler {
            public abstract boolean sendMessageDelayed(Message message, long delay);
            public abstract void removeCallbacks(Runnable callback);
        }
    ''',
    "android/os/Message.java": '''
        public class Message {
            public final Runnable callback;
            private Message(Runnable callback) { this.callback = callback; }
            public static Message obtain(Handler handler, Runnable callback) {
                return new Message(callback);
            }
        }
    ''',
    "android/os/PowerManager.java": '''
        public abstract class PowerManager {
            public static final int PARTIAL_WAKE_LOCK = 1;
            public abstract WakeLock newWakeLock(int type, String tag);
            public abstract static class WakeLock {
                public abstract void setReferenceCounted(boolean referenceCounted);
                public abstract void acquire();
                public abstract void release();
                public abstract boolean isHeld();
            }
        }
    ''',
    "android/os/SystemClock.java": '''
        public class SystemClock {
            public static long now;
            public static long uptime;
            public static long elapsedRealtime() { return now; }
            public static long uptimeMillis() { return uptime; }
        }
    ''',
    "android/util/Slog.java": '''
        public class Slog {
            public static void d(String tag, String message) {}
            public static void i(String tag, String message) {}
            public static void w(String tag, String message) {}
        }
    ''',
}


def replay(source, label, fixture=None, capture_output=False):
    if fixture is None:
        fixture = Path(__file__).with_name("Replay.java")
    with tempfile.TemporaryDirectory(prefix="stationary-") as temp:
        root = Path(temp)
        for filename, body in STUBS.items():
            path = root / filename
            path.parent.mkdir(parents=True, exist_ok=True)
            package = ".".join(Path(filename).parent.parts)
            path.write_text(f"package {package};\n{body}\n")
        detector = root / "AnyMotionDetector.java"
        detector.write_text(source)
        subprocess.run(
            ["javac", "-d", temp, *(str(path) for path in sorted(root.rglob("*.java"))),
             str(fixture)], check=True
        )
        return subprocess.run(
            ["java", "-cp", temp, f"com.android.server.{fixture.stem}", label],
            check=True, text=True, capture_output=capture_output
        ).stdout


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for snapshot in ("upstream", "prior", "candidate"):
        parser.add_argument(snapshot, type=Path, help="Checkout or extracted snapshot directory")
    args = parser.parse_args()
    print("snapshot,scenario,registration_attempts,registrations,sensor_callbacks,"
          "handler_posts,handler_deliveries,wakelock_ms,result", flush=True)
    for label, path in vars(args).items():
        replay((path / SOURCE).read_text(), label)


if __name__ == "__main__":
    main()
