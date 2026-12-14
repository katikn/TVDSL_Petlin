import java.lang.reflect.*;
import java.util.Arrays;

// External CLI driver, not part of the compiled Funny module.
public final class FunnyRunner {
    private static Object argument(String text, Class<?> type) {
        if (type == int.class) return Integer.parseInt(text);
        if (type == ImmutableIntArray.class) {
            if (!text.startsWith("[") || !text.endsWith("]"))
                throw new IllegalArgumentException("Expected [1,2,...]");
            String body = text.substring(1, text.length()-1).trim();
            int[] a = body.isEmpty() ? new int[0] : Arrays.stream(body.split(",", -1))
                .map(String::trim).mapToInt(Integer::parseInt).toArray();
            return ImmutableIntArray.of(a);
        }
        throw new IllegalArgumentException("Unsupported argument type: " + type);
    }
    public static void main(String[] args) throws Throwable {
        Class<?> cls = Class.forName(args[0]);
        Method method = null;
        for (Method m : cls.getDeclaredMethods())
            if (m.getName().equals(args[1]) && Modifier.isPublic(m.getModifiers())) method = m;
        if (method == null) throw new IllegalArgumentException("Unknown function: " + args[1]);
        Class<?>[] types = method.getParameterTypes();
        if (types.length != args.length-2) throw new IllegalArgumentException("Wrong argument count");
        Object[] values = new Object[types.length];
        for (int i=0; i<types.length; i++) values[i] = argument(args[i+2], types[i]);
        Object result;
        try { result = method.invoke(null, values); }
        catch (InvocationTargetException e) { throw e.getCause(); }
        if (result instanceof ImmutableIntArray) {
            ImmutableIntArray a = (ImmutableIntArray) result;
            int[] copy = new int[a.length()];
            for (int i=0; i<copy.length; i++) copy[i] = a.get(i);
            System.out.println(Arrays.toString(copy));
        } else if (result instanceof int[]) System.out.println(Arrays.toString((int[])result));
        else System.out.println(result);
    }
}
