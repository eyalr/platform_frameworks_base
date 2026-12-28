package com.android.server.location.gnss;

import android.content.Context;
import android.net.ConnectivityManager;
import android.net.Network;
import android.os.Looper;
import android.os.PowerManager;
import android.util.NtpTrustedTime;

import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.TimeUnit;
import java.util.function.Supplier;

/** Calls the GNSS demand and network-available entry points and records callbacks. */
public class GnssFixture {
    private final Looper looper = new Looper();
    private final PowerManager power = new PowerManager();
    private final NetworkTimeHelper helper;
    public final List<Long> injections = new ArrayList<>();

    public GnssFixture(NtpTrustedTime time, Supplier<Network> network, boolean periodic) {
        ConnectivityManager connectivity = new ConnectivityManager() {
            @Override
            public Network getActiveNetwork() {
                return network.get();
            }
        };
        Context context = new Context() {
            @Override
            public Object getSystemService(String name) {
                return switch (name) {
                    case CONNECTIVITY_SERVICE -> connectivity;
                    case POWER_SERVICE -> power;
                    default -> throw new IllegalArgumentException(name);
                };
            }
        };
        helper = new NtpNetworkTimeHelper(context, looper,
                (utc, reference, uncertainty) -> injections.add(reference), time);
        helper.setPeriodicTimeInjectionMode(periodic);
    }

    public static long freshnessLimit() {
        return NtpNetworkTimeHelper.NTP_INTERVAL;
    }

    public static long firstRetry() {
        return NtpNetworkTimeHelper.RETRY_INTERVAL;
    }

    public void demand() {
        helper.demandUtcTimeInjection();
    }

    public void onNetworkAvailable() {
        helper.onNetworkAvailable();
    }

    public void finish() throws InterruptedException {
        if (!power.lock.completed.tryAcquire(5, TimeUnit.SECONDS) || power.lock.held != 0) {
            throw new AssertionError("GNSS did not release its wake lock");
        }
        drainInjections();
    }

    public void drainInjections() {
        for (Runnable callback; (callback = looper.immediate.poll()) != null;) {
            callback.run();
        }
    }

    public List<Long> delays() {
        return looper.delayed.stream().map(Looper.Delayed::delay).toList();
    }

    public void runNextDelayed() {
        looper.delayed.remove().runnable().run();
    }
}
