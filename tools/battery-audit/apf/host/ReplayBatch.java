// Copyright 2026 The Android Open Source Project
// SPDX-License-Identifier: Apache-2.0
import java.net.URL;
import java.net.URLClassLoader;
import java.io.PrintStream;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.Arrays;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.stream.Collectors;

/** Run all compilers in one JVM so they see the same JDK Set.of iteration order. */
public final class ReplayBatch {
    public static void main(String[] args) throws Exception {
        // Keep program metadata separate from launcher diagnostics on stdout.
        try (var results = new PrintStream(Files.newOutputStream(Path.of(args[1])))) {
            final PrintStream previous = System.out;
            System.setOut(results);
            try {
                compileAll(Path.of(args[0]));
            } finally {
                System.setOut(previous);
            }
        }
    }

    private static void compileAll(Path jobFile) throws Exception {
        final Map<String, List<String[]>> batches;
        try (var rows = Files.lines(jobFile)) {
            batches = rows.map(row -> row.split("\t"))
                    .collect(Collectors.groupingBy(fields -> fields[0], LinkedHashMap::new,
                            Collectors.toList()));
        }
        for (var batch : batches.entrySet()) {
            final URL[] classpath = {Path.of(batch.getKey()).toUri().toURL()};
            try (var loader = new URLClassLoader(classpath, ClassLoader.getPlatformClassLoader())) {
                final Class<?> filter = Class.forName("android.net.apf.HostFilter", true, loader);
                final var compile = filter.getMethod("main", String[].class);
                for (String[] fields : batch.getValue()) {
                    final String[] fixtureArgs = Arrays.copyOfRange(fields, 1, fields.length);
                    compile.invoke(null, (Object) fixtureArgs);
                }
            }
        }
    }
}
