package io.github.pmcodernoob.dashboard;

import java.io.BufferedInputStream;
import java.io.BufferedWriter;
import java.io.IOException;
import java.io.OutputStreamWriter;
import java.lang.reflect.InvocationTargetException;
import java.lang.reflect.Method;
import java.lang.reflect.Modifier;
import java.nio.charset.StandardCharsets;

/**
 * One bounded command at a time over the already authorized ADB shell transport.
 * Supplies fixed keyevent arguments to the platform command used by /system/bin/input.
 *
 * Run build.sh here with an Android SDK and a JDK 17 installation.
 */
public final class RemoteInput {
    private RemoteInput() {}

    public static void main(String[] args) throws IOException {
        if (args.length != 0) return;
        Method input;
        try {
            Class<?> tool = Class.forName("com.android.commands.input.Input");
            input = tool.getMethod("main", String[].class);
            if (!Modifier.isStatic(input.getModifiers()) || input.getReturnType() != Void.TYPE) return;
        } catch (ReflectiveOperationException | LinkageError | SecurityException unsupported) {
            return;
        }

        BufferedInputStream in = new BufferedInputStream(System.in);
        BufferedWriter out = new BufferedWriter(new OutputStreamWriter(System.out, StandardCharsets.US_ASCII));
        reply(out, "DASHBOARD-INPUT-1");
        byte[] buf = new byte[24];
        int count = 0;
        boolean invalid = false;
        for (int b; (b = in.read()) != -1;) {
            if (b != '\n') {
                if (b < 32 || b > 126 || count >= buf.length) {
                    invalid = true;
                } else if (!invalid) {
                    buf[count++] = (byte) b;
                }
                continue;
            }
            String command = invalid ? "" : new String(buf, 0, count, StandardCharsets.US_ASCII);
            count = 0;
            invalid = false;
            if (command.equals("QUIT")) return;
            if (command.equals("PING")) {
                reply(out, "PONG");
                continue;
            }
            switch (command) {
                case "KEY 3": case "KEY 4":
                case "KEY 19": case "KEY 20": case "KEY 21": case "KEY 22": case "KEY 23":
                case "KEY 24": case "KEY 25": case "KEY 85": case "KEY 164":
                    try {
                        input.invoke(null, (Object) new String[]{"keyevent", command.substring(4)});
                    } catch (IllegalAccessException | InvocationTargetException | LinkageError failure) {
                        reply(out, "ERROR");
                        return;
                    }
                    reply(out, "OK");
                    break;
                default:
                    reply(out, "ERROR");
            }
        }
    }

    private static void reply(BufferedWriter out, String value) throws IOException {
        out.write(value);
        out.write('\n');
        out.flush();
    }
}
