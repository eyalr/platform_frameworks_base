import java.lang.management.ManagementFactory;
import java.util.*;
class BuilderProbe {
record Account(String name,String type) {}
record Target(Account account,String provider,int userId) {}
static class Bundle extends LinkedHashMap<String,Object> {}
final Target target;
final Bundle mImmutableExtras=new Bundle();
final boolean isPeriodic=false;
final long periodMillis=0,flexMillis=0;
static volatile String sink;
BuilderProbe(String name,String type,String provider,int extra) {
    target=new Target(new Account(name,type),provider,0);
    if(extra>0) mImmutableExtras.put("query","x".repeat(extra));
}
static void extrasToStringBuilder(Bundle b,StringBuilder out) {
    out.append('[');
    for(String key:b.keySet()) out.append(key).append('=').append(b.get(key)).append(' ');
    out.append(']');
}
    private static final String KEY_PROVIDER = "provider: ";
    private static final String KEY_ACCOUNT_NAME = " account {name=";
    private static final String KEY_USER = ", user=";
    private String toKey() {
        final Bundle extras = mImmutableExtras;
        StringBuilder sb = new StringBuilder();
        sb.append(KEY_PROVIDER).append(target.provider)
                .append(KEY_ACCOUNT_NAME).append(target.account.name)
                .append(KEY_USER).append(target.userId)
                .append(", type=").append(target.account.type).append('}');
        sb.append(" isPeriodic: ").append(isPeriodic);
        sb.append(" period: ").append(periodMillis);
        sb.append(" flex: ").append(flexMillis);
        sb.append(" extras: ");
        extrasToStringBuilder(extras, sb);
        return sb.toString();
    }
    private String sizedKey() {
        final Bundle extras = mImmutableExtras;
        StringBuilder sb = new StringBuilder(128);
        sb.append(KEY_PROVIDER).append(target.provider)
                .append(KEY_ACCOUNT_NAME).append(target.account.name)
                .append(KEY_USER).append(target.userId)
                .append(", type=").append(target.account.type).append('}');
        sb.append(" isPeriodic: ").append(isPeriodic);
        sb.append(" period: ").append(periodMillis);
        sb.append(" flex: ").append(flexMillis);
        sb.append(" extras: ");
        extrasToStringBuilder(extras, sb);
        return sb.toString();
    }    private String sized142Key() {
        final Bundle extras = mImmutableExtras;
        StringBuilder sb = new StringBuilder(142);
        sb.append(KEY_PROVIDER).append(target.provider)
                .append(KEY_ACCOUNT_NAME).append(target.account.name)
                .append(KEY_USER).append(target.userId)
                .append(", type=").append(target.account.type).append('}');
        sb.append(" isPeriodic: ").append(isPeriodic);
        sb.append(" period: ").append(periodMillis);
        sb.append(" flex: ").append(flexMillis);
        sb.append(" extras: ");
        extrasToStringBuilder(extras, sb);
        return sb.toString();
    }
static double[] sample(BuilderProbe item,int variant) {
    var m=(com.sun.management.ThreadMXBean)ManagementFactory.getThreadMXBean();
    long c=m.getCurrentThreadCpuTime(), a=m.getCurrentThreadAllocatedBytes();
    for(int n=0;n<100_000;n++) sink=variant==3?item.sized142Key():variant==2?item.sizedKey():item.toKey();
    return new double[]{(m.getCurrentThreadCpuTime()-c)/100000d,
        (m.getCurrentThreadAllocatedBytes()-a)/100000d};
}
public static void main(String[] args) {
    int trial=Integer.parseInt(args[0]);
    if(trial==0) System.out.println("fork,key_length,variant,cpu_ns_median,bytes_median");
    for(var item:List.of(new BuilderProbe("a","t","p",0),
            new BuilderProbe("sync-user@example.test","com.example.account","com.android.contacts",0),
            new BuilderProbe("x".repeat(39),"t","p",0),
            new BuilderProbe("x".repeat(52),"t","p",0),
            new BuilderProbe("sync-user@example.test","com.example.account","com.android.contacts",103),
            new BuilderProbe("sync-user@example.test","com.example.account","com.android.contacts",130),
            new BuilderProbe("sync-user@example.test","com.example.account","com.android.contacts",175))) {
        if(!item.toKey().equals(item.sizedKey()) || !item.toKey().equals(item.sized142Key())) throw new AssertionError("key parity");
        double[][] c=new double[4][7],a=new double[4][7];
        for(int round=-5;round<7;round++) for(int step=0;step<4;step++) {
            int v=Math.floorMod(trial+round+step,4);
            var x=sample(item,v);
            if(round>=0){c[v][round]=x[0];a[v][round]=x[1];}
        }
        for(int v=0;v<4;v++) {
            Arrays.sort(c[v]);Arrays.sort(a[v]);
            System.out.printf(Locale.ROOT,"%d,%d,%s,%.1f,%.0f%n",trial,item.toKey().length(),
                new String[]{"Default-A","Default-B","128","142"}[v],c[v][3],a[v][3]);
        }
    }
}
}
