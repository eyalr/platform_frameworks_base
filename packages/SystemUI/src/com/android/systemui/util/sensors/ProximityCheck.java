/*
 * Copyright (C) 2021 The Android Open Source Project
 *
 * Licensed under the Apache License, Version 2.0 (the "License");
 * you may not use this file except in compliance with the License.
 * You may obtain a copy of the License at
 *
 *      http://www.apache.org/licenses/LICENSE-2.0
 *
 * Unless required by applicable law or agreed to in writing, software
 * distributed under the License is distributed on an "AS IS" BASIS,
 * WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
 * See the License for the specific language governing permissions and
 * limitations under the License.
 */

package com.android.systemui.util.sensors;

import com.android.systemui.dagger.qualifiers.Main;
import com.android.systemui.util.concurrency.DelayableExecutor;

import java.util.ArrayList;
import java.util.List;
import java.util.function.Consumer;

import javax.inject.Inject;

/**
 * Convenience class allowing for briefly checking the proximity sensor.
 */
public class ProximityCheck {

    private final ProximitySensor mSensor;
    private final DelayableExecutor mDelayableExecutor;
    private List<Consumer<Boolean>> mCallbacks = new ArrayList<>();
    private final ThresholdSensor.Listener mListener;
    private Timeout mTimeout;

    @Inject
    public ProximityCheck(
            ProximitySensor sensor,
            @Main DelayableExecutor delayableExecutor) {
        mSensor = sensor;
        mSensor.setTag("prox_check");
        mDelayableExecutor = delayableExecutor;
        mListener = event -> finishCheck(event, true /* cancelTimeout */);
    }

    /** Set a descriptive tag for the sensors registration. */
    public void setTag(String tag) {
        mSensor.setTag(tag);
    }

    /**
     * Query the proximity sensor, timing out if no result.
     */
    public void check(long timeoutMs, Consumer<Boolean> callback) {
        if (!mSensor.isLoaded()) {
            callback.accept(null);
            return;
        }
        mCallbacks.add(callback);
        if (mTimeout == null) {
            Timeout timeout = new Timeout();
            mTimeout = timeout;
            timeout.mCancel = mDelayableExecutor.executeDelayed(timeout, timeoutMs);
            mSensor.register(mListener);
        }
    }

    /**
     * Cleanup after no longer needed.
     */
    public void destroy() {
        mSensor.destroy();
    }

    private void finishCheck(ThresholdSensorEvent proximityEvent, boolean cancelTimeout) {
        Timeout timeout = mTimeout;
        if (timeout == null) {
            return;
        }
        mTimeout = null;
        if (cancelTimeout) {
            timeout.mCancel.run();
        }
        // Move the callbacks to a local to avoid ConcurrentModificationException
        List<Consumer<Boolean>> oldCallbacks = mCallbacks;
        mCallbacks = new ArrayList<>();
        // Unregister from the ProximitySensor to ensure a re-entrant check will re-register
        mSensor.unregister(mListener);
        // Notify the callbacks
        oldCallbacks.forEach(
                booleanConsumer ->
                        booleanConsumer.accept(
                                proximityEvent == null ? null : proximityEvent.getBelow()));
    }

    private final class Timeout implements Runnable {
        private Runnable mCancel;

        @Override
        public void run() {
            if (mTimeout == this) {
                finishCheck(null, false /* cancelTimeout */);
            }
        }
    }
}
