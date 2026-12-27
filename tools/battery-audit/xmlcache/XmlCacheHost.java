import java.io.IOException;
import java.lang.management.ManagementFactory;
import java.lang.management.ThreadMXBean;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayDeque;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.HashSet;
import java.util.List;
import java.util.Locale;
import java.util.SplittableRandom;
import java.util.concurrent.Executors;
import java.util.function.Function;

@interface NonNull {}
@interface AnyRes {}

class NotFoundException extends RuntimeException {
    NotFoundException(String message) { super(message); }
}

interface ResourceCache {
    XmlResourceParser loadXmlResourceParser(String file, int id, int cookie, String type, boolean flags);
    void flushLayoutCache();
}

record Request(int cookie, String file) {}
record XmlResourceParser(int id, int cookie, String file, boolean flags) {}

class TestAssets {
    final boolean fast;
    int opens;
    int liveBlocks;
    int closes;
    boolean returnNullOnOpen;
    boolean throwOnOpen;
    boolean returnNullOnParser;
    boolean throwOnParser;

    TestAssets(boolean fast) { this.fast = fast; }

    XmlBlock openXmlBlockAsset(int cookie, String file, boolean flags) throws IOException {
        opens++;
        if (throwOnOpen) throw new IOException("open");
        if (returnNullOnOpen) return null;
        liveBlocks++;
        return new XmlBlock(this, cookie, file, flags);
    }
}

class XmlBlock {
    final TestAssets assets;
    final XmlResourceParser parser;
    boolean closed;

    XmlBlock(TestAssets assets, int cookie, String file, boolean flags) {
        this.assets = assets;
        parser = new XmlResourceParser(1, cookie, file, flags);
    }

    XmlResourceParser newParser(int id) {
        if (closed) throw new AssertionError("read from a closed block");
        if (assets.fast) return parser; // Timing excludes parser allocation and work.
        if (assets.throwOnParser) throw new IllegalStateException("newParser");
        if (assets.returnNullOnParser) return null;
        return new XmlResourceParser(id, parser.cookie(), parser.file(), parser.flags());
    }

    void close() {
        if (closed) throw new AssertionError("double close");
        closed = true;
        assets.closes++;
        assets.liveBlocks--;
    }
}

public class XmlCacheHost {
    static final int CAPACITY = 4;
    static final int TIMED_ACCESSES = 2_000_000;
    static final ThreadMXBean THREAD_CLOCK = ManagementFactory.getThreadMXBean();
    static volatile int blackhole;

    // The SIEVE reference tracks the hand by request identity, not by production slot indices.
    static class QueuePolicy {
        final List<Request> order = new ArrayList<>();
        final HashSet<Request> visited = new HashSet<>();
        final String type;
        Request hand;

        QueuePolicy(String type) { this.type = type; }

        boolean access(Request key) {
            if (order.contains(key)) {
                if (type.equals("LRU") || type.equals("MRU")) {
                    order.remove(key);
                    order.add(key);
                } else if (!type.equals("FIFO")) {
                    visited.add(key);
                }
                return true;
            }
            if (order.size() == CAPACITY) {
                if (type.equals("SIEVE")) {
                    if (hand == null) hand = order.get(0);
                    while (visited.remove(hand)) {
                        int next = order.indexOf(hand) + 1;
                        hand = order.get(next % order.size());
                    }
                    int next = order.indexOf(hand) + 1;
                    Request victim = hand;
                    hand = next == order.size() ? null : order.get(next);
                    order.remove(victim);
                } else if (type.equals("MRU")) {
                    order.remove(order.size() - 1);
                } else {
                    Request victim = order.remove(0);
                    while (type.equals("CLOCK") && visited.remove(victim)) {
                        order.add(victim);
                        victim = order.remove(0);
                    }
                }
            }
            order.add(key);
            return false;
        }

        void reset() {
            order.clear();
            visited.clear();
            hand = null;
        }
    }

    // Admission experiment only. Four ghost keys retain metadata, never XmlBlocks.
    static class TwoTouchSieve extends QueuePolicy {
        final ArrayDeque<Request> ghosts = new ArrayDeque<>();

        TwoTouchSieve() { super("SIEVE"); }

        @Override boolean access(Request key) {
            if (order.size() == CAPACITY && !order.contains(key) && !ghosts.remove(key)) {
                if (ghosts.size() == CAPACITY) ghosts.removeFirst();
                ghosts.addLast(key);
                return false;
            }
            return super.access(key);
        }

        @Override void reset() {
            super.reset();
            ghosts.clear();
        }
    }

    // One-bit randomized second chance, used as a model rather than a platform patch.
    static int randomSecondChanceMisses(List<Request> trace, long seed) {
        Request[] slots = new Request[CAPACITY];
        SplittableRandom random = new SplittableRandom(seed);
        int visited = 0;
        int used = 0;
        int misses = 0;
        for (Request request : trace) {
            if (request == null) {
                Arrays.fill(slots, null);
                visited = 0;
                used = 0;
                continue;
            }
            int slot = 0;
            while (slot < used && !request.equals(slots[slot])) slot++;
            if (slot < used) {
                visited |= 1 << slot;
                continue;
            }
            misses++;
            if (used < CAPACITY) {
                slot = used++;
            } else {
                slot = random.nextInt(CAPACITY);
                while ((visited & (1 << slot)) != 0) {
                    visited &= ~(1 << slot);
                    slot = random.nextInt(CAPACITY);
                }
            }
            slots[slot] = request;
        }
        return misses;
    }

    static void require(boolean condition, String message) {
        if (!condition) throw new AssertionError(message);
    }

    static XmlResourceParser load(ResourceCache cache, Request key, int id, boolean flags) {
        return cache.loadXmlResourceParser(key.file(), id, key.cookie(), "layout", flags);
    }

    static void notFound(Runnable test, Class<?> cause) {
        try {
            test.run();
        } catch (NotFoundException error) {
            require(error.getMessage().contains("from xml type layout resource ID #0x"), "message");
            require(cause == null ? error.getCause() == null : cause.isInstance(error.getCause()),
                    "unexpected cause: " + error.getCause());
            return;
        }
        throw new AssertionError("expected NotFoundException");
    }

    static void behavior(Function<TestAssets, ResourceCache> factory) throws Exception {
        TestAssets assets = new TestAssets(false);
        ResourceCache cache = factory.apply(assets);
        Request first = new Request(1, "res/layout/item.xml");
        Request equalFile = new Request(1, new String(first.file()));
        Request otherCookie = new Request(2, first.file());
        notFound(() -> load(cache, first, 0, true), null);
        require(assets.opens == 0, "ID 0 called open");
        require(load(cache, first, 1, true).flags(), "open did not receive feature flag");
        // Stock identity uses only cookie and value-equal file; a parser still gets its caller ID.
        XmlResourceParser alias = load(cache, equalFile, 2, false);
        require(alias.id() == 2 && alias.flags() && assets.opens == 1, "stock cache key changed");
        require(!load(cache, otherCookie, 3, false).flags() && assets.opens == 2, "cookie ignored");

        Request distinct = new Request(0, "res/layout/miss.xml");
        assets.returnNullOnOpen = true;
        notFound(() -> load(cache, distinct, 4, false), null);
        assets.returnNullOnOpen = false;
        assets.throwOnOpen = true;
        notFound(() -> load(cache, distinct, 4, false), IOException.class);
        assets.throwOnOpen = false;
        require(assets.liveBlocks == 2 && assets.closes == 0, "failed open modified cache");

        assets.returnNullOnParser = true;
        require(load(cache, first, 5, true) == null, "null parser on hit");
        require(load(cache, distinct, 5, false) == null, "null parser on miss");
        require(assets.liveBlocks == 3, "null parser did not preserve block ownership");
        assets.returnNullOnParser = false;
        require(load(cache, distinct, 6, false).id() == 6, "inserted null-parser block unavailable");
        assets.throwOnParser = true;
        notFound(() -> load(cache, first, 7, true), IllegalStateException.class);
        Request throwing = new Request(0, "res/layout/parser_throw.xml");
        notFound(() -> load(cache, throwing, 7, false), IllegalStateException.class);
        assets.throwOnParser = false;
        require(assets.liveBlocks == 4, "throwing parser did not preserve block ownership");
        int currentOpens = assets.opens;
        load(cache, throwing, 7, false);
        require(assets.opens == currentOpens, "throwing parser block reopened");

        for (int i = 0; i < 20; i++) {
            load(cache, key(i), 8 + i, false);
            require(assets.liveBlocks == CAPACITY, "cache ownership after eviction");
        }
        cache.flushLayoutCache();
        require(assets.liveBlocks == 0, "flush left blocks open");
        int closed = assets.closes;
        cache.flushLayoutCache();
        require(assets.closes == closed, "empty flush closed a previous entry");
        require(load(cache, key(11), 1, false).id() == 1, "load after flush");

        try (var threads = Executors.newFixedThreadPool(4)) {
            List<java.util.concurrent.Future<?>> results = new ArrayList<>();
            for (int thread = 0; thread < 4; thread++) {
                final int worker = thread;
                results.add(threads.submit(() -> {
                    for (int i = 0; i < 1_000; i++) {
                        if ((i % 11) == 0) cache.flushLayoutCache();
                        Request request = key((i + worker) % 9);
                        XmlResourceParser parser = load(cache, request, i + 1, false);
                        require(parser.file().equals(request.file()) && parser.cookie() == request.cookie()
                                && parser.id() == i + 1, "concurrent parse returned wrong resource");
                    }
                }));
            }
            for (var result : results) result.get();
        }
        cache.flushLayoutCache();
        require(assets.liveBlocks == 0 && assets.closes == assets.opens - 2, "block leak after flush");
    }

    static Request key(int index) {
        return new Request(index % 3 + 1, "res/layout/key" + index + ".xml");
    }

    static int countOpens(List<Request> trace, Function<TestAssets, ResourceCache> factory, String model) {
        TestAssets assets = new TestAssets(true);
        ResourceCache cache = factory.apply(assets);
        QueuePolicy reference = new QueuePolicy(model);
        for (Request request : trace) {
            if (request == null) {
                cache.flushLayoutCache();
                reference.reset();
                continue;
            }
            int before = assets.opens;
            load(cache, request, 1, false);
            boolean hit = reference.access(request);
            require(assets.opens - before == (hit ? 0 : 1),
                    model + " mismatch for request " + request);
            require(assets.liveBlocks <= CAPACITY, "exceeded cache capacity");
        }
        cache.flushLayoutCache();
        require(assets.liveBlocks == 0, "block leak");
        return assets.opens;
    }

    static int simulatedMisses(List<Request> trace, QueuePolicy policy) {
        int misses = 0;
        for (Request key : trace) {
            if (key == null) policy.reset();
            else if (!policy.access(key)) misses++;
        }
        return misses;
    }

    static int optimalMisses(List<Request> trace) {
        // Precompute next-use positions within each flush-delimited session.
        var last = new java.util.HashMap<Request, Integer>();
        int[] next = new int[trace.size()];
        for (int i = trace.size() - 1; i >= 0; i--) {
            Request key = trace.get(i);
            if (key == null) last.clear();
            else {
                Integer previous = last.put(key, i);
                next[i] = previous == null ? Integer.MAX_VALUE : previous;
            }
        }
        var cached = new java.util.HashMap<Request, Integer>();
        int misses = 0;
        for (int i = 0; i < trace.size(); i++) {
            Request key = trace.get(i);
            if (key == null) {
                cached.clear();
                continue;
            }
            if (!cached.containsKey(key)) {
                misses++;
                if (cached.size() == CAPACITY) {
                    Request victim = null;
                    int farthest = -1;
                    for (var entry : cached.entrySet()) {
                        if (entry.getValue() > farthest) {
                            victim = entry.getKey();
                            farthest = entry.getValue();
                        }
                    }
                    cached.remove(victim);
                }
            }
            cached.put(key, next[i]);
        }
        return misses;
    }

    static void report(String name, List<Request> trace) {
        int requests = (int) trace.stream().filter(key -> key != null).count();
        int[] randomized = new int[128];
        for (int seed = 0; seed < randomized.length; seed++) {
            randomized[seed] = randomSecondChanceMisses(trace, seed);
        }
        Arrays.sort(randomized);
        double median = (randomized[63] + randomized[64]) / 2.0;
        System.out.printf(Locale.ROOT, "%s,%d,%d,%d,%d,%d,%d,%d,%d,%.1f,%d,%d%n", name, requests,
                countOpens(trace, StockCache::new, "FIFO"),
                simulatedMisses(trace, new QueuePolicy("LRU")),
                simulatedMisses(trace, new QueuePolicy("CLOCK")),
                countOpens(trace, SieveCache::new, "SIEVE"),
                simulatedMisses(trace, new QueuePolicy("MRU")),
                simulatedMisses(trace, new TwoTouchSieve()),
                optimalMisses(trace), median, randomized[0], randomized[127]);
    }

    static List<Request> repeated(int count, int... pattern) {
        List<Request> trace = new ArrayList<>();
        for (int i = 0; i < count; i++) {
            for (int index : pattern) trace.add(key(index));
        }
        return trace;
    }

    static List<Request> hotAndScan() {
        List<Request> trace = new ArrayList<>();
        for (int i = 0; i < 200; i++) {
            trace.add(key(0));
            trace.add(key(1));
            trace.add(key(2 + i));
        }
        return trace;
    }

    static List<Request> randomTrace() {
        List<Request> trace = new ArrayList<>();
        SplittableRandom random = new SplittableRandom(9281);
        for (int i = 0; i < 20_000; i++) {
            if ((i % 499) == 0) trace.add(null);
            trace.add(key(random.nextInt(12)));
        }
        return trace;
    }

    static List<Request> phaseShift() {
        List<Request> trace = new ArrayList<>();
        for (int phase = 0; phase < 100; phase++) {
            int offset = phase * 3;
            trace.addAll(repeated(4, offset, offset + 1, offset + 2, offset + 3, offset + 4, offset + 1));
        }
        return trace;
    }

    static List<Request> readTrace(Path path) throws IOException {
        List<Request> trace = new ArrayList<>();
        for (String line : Files.readAllLines(path)) {
            if (line.equals("# flush")) {
                trace.add(null);
            } else if (!line.isBlank() && !line.startsWith("#") && !line.equals("cookie\tfile")) {
                String[] row = line.split("\t", -1);
                require(row.length == 2 && !row[1].isEmpty(), "bad trace row in " + path);
                trace.add(new Request(Integer.parseInt(row[0]), row[1]));
            }
        }
        return trace;
    }

    static double hotTime(ResourceCache cache, Request[] work) {
        int result = 0;
        long start = THREAD_CLOCK.getCurrentThreadCpuTime();
        for (int i = 0; i < TIMED_ACCESSES; i++) {
            result += load(cache, work[i & (work.length - 1)], 1, false).cookie();
        }
        long elapsed = THREAD_CLOCK.getCurrentThreadCpuTime() - start;
        blackhole = result;
        return (double) elapsed / TIMED_ACCESSES;
    }

    static void timing() {
        if (!THREAD_CLOCK.isCurrentThreadCpuTimeSupported()) {
            System.out.println("Host current-thread CPU timer unavailable.");
            return;
        }
        if (!THREAD_CLOCK.isThreadCpuTimeEnabled()) THREAD_CLOCK.setThreadCpuTimeEnabled(true);
        TestAssets stockAssets = new TestAssets(true);
        TestAssets sieveAssets = new TestAssets(true);
        ResourceCache stock = new StockCache(stockAssets);
        ResourceCache sieve = new SieveCache(sieveAssets);
        Request[] work = {key(0), key(1), key(2), key(3), key(0), key(1), key(0), key(2)};
        for (int i = 0; i < 8; i++) {
            hotTime(stock, work);
            hotTime(sieve, work);
        }
        double[] a = new double[11];
        double[] b = new double[11];
        for (int i = 0; i < a.length; i++) {
            if (i % 2 == 0) {
                a[i] = hotTime(stock, work);
                b[i] = hotTime(sieve, work);
            } else {
                b[i] = hotTime(sieve, work);
                a[i] = hotTime(stock, work);
            }
        }
        require(stockAssets.opens == CAPACITY && sieveAssets.opens == CAPACITY, "warm timing missed");
        Arrays.sort(a);
        Arrays.sort(b);
        System.out.printf(Locale.ROOT, "host_hot_hit_thread_cpu_ns,median,min,max%n"
                        + "stock,%.2f,%.2f,%.2f%nsieve,%.2f,%.2f,%.2f%n",
                a[a.length / 2], a[0], a[a.length - 1], b[b.length / 2], b[0], b[b.length - 1]);
    }

    public static void main(String[] args) throws Exception {
        behavior(StockCache::new);
        behavior(SieveCache::new);
        require(optimalMisses(repeated(2, 0, 1, 2, 3, 4)) == 6, "offline oracle sanity check");
        System.out.println("PASS: original and patched method behavior checks");
        System.out.println("workload,requests,FIFO_actual,LRU_model,CLOCK_model,SIEVE_actual,MRU_model,"
                + "SIEVE_two_touch_model,Belady_model,random_second_chance_median,"
                + "random_second_chance_min,random_second_chance_max");
        report("fit_four", repeated(1_000, 0, 1, 2, 3));
        report("stride_five", repeated(1_000, 0, 1, 2, 3, 4));
        report("hot_pair_and_unique_scan", hotAndScan());
        report("shifting_overlap", phaseShift());
        report("random_with_flushes", randomTrace());
        report("adverse_to_sieve", repeated(400, 0, 1, 5, 5, 1, 2, 3, 4, 4, 3, 2, 0, 1, 5, 4, 2));
        for (int i = 1; i < args.length; i++) {
            Path path = Path.of(args[i]);
            report(path.getFileName().toString(), readTrace(path));
        }
        System.out.println("PASS: stock and patched opens match independent FIFO and SIEVE decisions on every access");
        if (args[0].equals("timing")) timing();
    }
}
