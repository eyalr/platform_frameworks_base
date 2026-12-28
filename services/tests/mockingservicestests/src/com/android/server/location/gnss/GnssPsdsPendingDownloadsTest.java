/*
 * Copyright (C) 2026 The Android Open Source Project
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

package com.android.server.location.gnss;

import static org.junit.Assert.assertNotSame;
import static org.junit.Assert.assertNull;
import static org.junit.Assert.assertSame;

import android.platform.test.annotations.Presubmit;

import androidx.test.filters.SmallTest;
import androidx.test.runner.AndroidJUnit4;

import com.android.server.location.gnss.GnssLocationProvider.PsdsPendingDownloads;

import org.junit.Test;
import org.junit.runner.RunWith;

@Presubmit
@SmallTest
@RunWith(AndroidJUnit4.class)
public class GnssPsdsPendingDownloadsTest {
    private static final int LONG_TERM = GnssPsdsDownloader.LONG_TERM_PSDS_SERVER_INDEX;
    private static final int REALTIME = 3;

    private final PsdsPendingDownloads mPending = new PsdsPendingDownloads();

    @Test
    public void successRetiresSameTypeRetryDeferredAfterStart() {
        Object retry = new Object();
        Object otherTypeRetry = new Object();

        mPending.defer(LONG_TERM, retry);
        mPending.defer(REALTIME, otherTypeRetry);
        assertSame(retry, mPending.get(LONG_TERM));

        mPending.complete(LONG_TERM, null, retry);

        assertNull(mPending.get(LONG_TERM));
        assertSame(otherTypeRetry, mPending.get(REALTIME));
    }

    @Test
    public void explicitDemandArrivesBeforeRetry() {
        mPending.defer(LONG_TERM, null);
        Object explicitDemand = mPending.get(LONG_TERM);
        Object retry = new Object();

        mPending.defer(LONG_TERM, retry);
        mPending.complete(LONG_TERM, null, retry);

        assertSame(explicitDemand, mPending.get(LONG_TERM));
    }

    @Test
    public void explicitDemandArrivesAfterRetry() {
        Object retry = new Object();
        mPending.defer(LONG_TERM, retry);
        mPending.defer(LONG_TERM, null);
        Object explicitDemand = mPending.get(LONG_TERM);
        assertNotSame(retry, explicitDemand);

        mPending.complete(LONG_TERM, null, retry);

        assertSame(explicitDemand, mPending.get(LONG_TERM));
    }

    @Test
    public void successCompletesPendingDemandObservedAtStart() {
        mPending.defer(LONG_TERM, null);
        Object pendingAtStart = mPending.get(LONG_TERM);

        mPending.complete(LONG_TERM, pendingAtStart, null);

        assertNull(mPending.get(LONG_TERM));
    }

    @Test
    public void successDoesNotCompleteNewerDemand() {
        mPending.defer(LONG_TERM, null);
        Object pendingAtStart = mPending.get(LONG_TERM);
        mPending.defer(LONG_TERM, null);
        Object newerDemand = mPending.get(LONG_TERM);
        assertNotSame(pendingAtStart, newerDemand);

        mPending.complete(LONG_TERM, pendingAtStart, null);

        assertSame(newerDemand, mPending.get(LONG_TERM));
    }
}
