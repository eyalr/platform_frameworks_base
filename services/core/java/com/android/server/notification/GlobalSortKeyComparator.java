/*
 * Copyright (C) 2014 The Android Open Source Project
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
package com.android.server.notification;

import android.util.Slog;

import java.util.Comparator;

/**
 * Sorts notifications by their global sort key.
 */
public class GlobalSortKeyComparator implements Comparator<NotificationRecord> {
    private final static String TAG = "GlobalSortComp";

    @Override
    public int compare(NotificationRecord left, NotificationRecord right) {
        final long leftOrder = left.getGlobalSortKeyOrder();
        final long rightOrder = right.getGlobalSortKeyOrder();
        final long missing = NotificationRecord.NO_GLOBAL_SORT_KEY_ORDER;
        if (leftOrder == missing || rightOrder == missing) {
            final String leftKey = left.getGlobalSortKey();
            if (leftKey == null) {
                Slog.wtf(TAG, "Missing left global sort key: " + left);
                return 1;
            }
            final String rightKey = right.getGlobalSortKey();
            if (rightKey == null) {
                Slog.wtf(TAG, "Missing right global sort key: " + right);
                return -1;
            }
            return leftKey.compareTo(rightKey);
        }

        // Compare the fixed fields through app-key type before considering app key text.
        final int fixedOrder = Long.compare(leftOrder >>> 16, rightOrder >>> 16);
        if (fixedOrder != 0) {
            return fixedOrder;
        }
        final String leftAppKey = left.getGlobalSortKeyText();
        final String rightAppKey = right.getGlobalSortKeyText();
        if (leftAppKey != null) {
            final int appOrder = leftAppKey.compareTo(rightAppKey);
            if (appOrder < 0) {
                if (rightAppKey.startsWith(leftAppKey)) {
                    return NotificationRecord.compareGlobalSortKeySuffix(leftOrder, rightAppKey,
                            leftAppKey.length(), rightOrder);
                }
                return appOrder;
            }
            if (appOrder > 0) {
                if (leftAppKey.startsWith(rightAppKey)) {
                    return -NotificationRecord.compareGlobalSortKeySuffix(rightOrder, leftAppKey,
                            rightAppKey.length(), leftOrder);
                }
                return appOrder;
            }
        }
        return Long.compare(leftOrder, rightOrder);
    }
}
