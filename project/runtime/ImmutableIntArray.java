import java.util.Arrays;

// Local compatible test runtime. For submission prefer the course JAR.
public final class ImmutableIntArray {
    private final int[] data;
    private ImmutableIntArray(int[] data) { this.data = data; }
    public static ImmutableIntArray of(int... elems) { return copyOf(elems); }
    public static ImmutableIntArray copyOf(int[] src) { return new ImmutableIntArray(src.clone()); }
    public int length() { return data.length; }
    public int get(int idx) { return data[idx]; }
    public ImmutableIntArray with(int idx, int value) {
        if (idx < 0) throw new ArrayIndexOutOfBoundsException(idx);
        int[] next = Arrays.copyOf(data, Math.max(data.length, Math.addExact(idx, 1)));
        next[idx] = value;
        return new ImmutableIntArray(next);
    }
}
