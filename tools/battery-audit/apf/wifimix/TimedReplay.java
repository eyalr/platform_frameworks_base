// Copyright 2026 The Android Open Source Project
// SPDX-License-Identifier: Apache-2.0
import java.io.BufferedReader;
import java.io.InputStreamReader;
import java.net.URL;
import java.net.URLClassLoader;
import java.nio.file.Path;
import java.util.Arrays;
import java.util.HashMap;
import java.util.Map;

/** Keep each production filter's state while its bytecode runs in the native replay. */
public final class TimedReplay {
    public static void main(String[] args) throws Exception {
        final Map<String, Class<?>> variants = new HashMap<>();
        for (String path : args) {
            final URL[] classpath = {Path.of(path).toUri().toURL()};
            final var loader = new URLClassLoader(classpath, ClassLoader.getPlatformClassLoader());
            variants.put(path, Class.forName("android.net.apf.HostFilter", true, loader));
        }
        Object filter = null;
        try (var input = new BufferedReader(new InputStreamReader(System.in))) {
            for (String line; (line = input.readLine()) != null; ) {
                final String[] fields = line.split("\t");
                switch (fields[0]) {
                    case "start":
                        filter = variants.get(fields[1]).getMethod("start", String[].class)
                                .invoke(null, (Object) Arrays.copyOfRange(fields, 2, fields.length));
                        break;
                    case "ra":
                        filter.getClass().getMethod("receive", int.class, String.class)
                                .invoke(filter, Integer.parseInt(fields[1]), fields[2]);
                        break;
                    default:
                        throw new IllegalArgumentException("Unknown replay command " + fields[0]);
                }
                System.out.println(filter.getClass().getMethod("snapshot").invoke(filter));
            }
        }
    }
}
