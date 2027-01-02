package de.molli.picochess.original;

import android.util.Base64;
import java.io.*;
import java.nio.charset.StandardCharsets;
import java.util.concurrent.ArrayBlockingQueue;
import java.util.concurrent.TimeUnit;

/** App-owned headless Scid worker. No network listener and no external paths. */
final class AndroidGamesWorker {
    private static final String READY = "PICO_SCID_READY";
    private static final int MAX_LINE = 4 * 1024 * 1024;
    private final File executable, coreRoot;
    private final Object lifecycle = new Object();
    private Worker active;
    private boolean closed;

    AndroidGamesWorker(File executable, File coreRoot) throws IOException {
        this.executable = executable.getCanonicalFile();
        this.coreRoot = coreRoot.getCanonicalFile();
    }

    private static final class Worker {
        final Process process;
        final File directory;
        final ArrayBlockingQueue<String> responses = new ArrayBlockingQueue<>(4);
        Worker(Process process, File directory) {
            this.process = process;
            this.directory = directory;
            Thread reader = new Thread(this::read, "pico-scid-stdout");
            reader.setDaemon(true);
            reader.start();
            // Android 24/25 have no ProcessBuilder.redirectError(File).
            // Drain the separate stderr pipe without contaminating the protocol.
            if(android.os.Build.VERSION.SDK_INT<26){
                Thread errors=new Thread(()->{
                    try(InputStream input=process.getErrorStream()){
                        byte[] discard=new byte[4096];
                        while(input.read(discard)!=-1){}
                    }catch(IOException ignored){}
                },"pico-scid-stderr");
                errors.setDaemon(true);errors.start();
            }
        }
        void read() {
            try (InputStream input = new BufferedInputStream(process.getInputStream())) {
                ByteArrayOutputStream line = new ByteArrayOutputStream(8192);
                for (int c; (c = input.read()) != -1;) {
                    if (c == '\n') {
                        if (!responses.offer(line.toString("US-ASCII").trim())) break;
                        line.reset();
                    } else {
                        if (line.size() >= MAX_LINE) break;
                        line.write(c);
                    }
                }
            } catch (IOException ignored) {
            } finally { responses.offer(""); }
        }
        String next() throws IOException {
            try {
                String s = responses.poll(5, TimeUnit.SECONDS);
                if (s == null || s.isEmpty()) throw new IOException("Scid did not finish its query");
                return s;
            } catch (InterruptedException e) {
                Thread.currentThread().interrupt();
                throw new IOException("Scid query interrupted", e);
            }
        }
        boolean alive() {
            try { process.exitValue(); return false; }
            catch (IllegalThreadStateException stillRunning) { return true; }
        }
        void stop() {
            if (android.os.Build.VERSION.SDK_INT >= 26) process.destroyForcibly();
            else process.destroy();
        }
    }

    public synchronized String query(String root, String fen) throws IOException {
        if (fen == null || !fen.matches("[A-Za-z0-9 /+-]{10,128}"))
            throw new IOException("Invalid chess position");
        File dir = new File(root).getCanonicalFile();
        File bundle = dir.getParentFile();
        if (bundle == null || !coreRoot.equals(bundle.getParentFile()) ||
            !bundle.getName().matches("core-[0-9a-f]{16}") || !"gamesdb".equals(dir.getName()))
            throw new IOException("Unexpected Games database location");
        Worker w;
        boolean start = false;
        synchronized (lifecycle) {
            if (closed) throw new IOException("Games worker is closed");
            if (active == null || !active.directory.equals(dir) || !active.alive()) {
                if (active != null) active.stop();
                File script = new File(dir,"pico_android_games.tcl");
                if (!executable.canExecute() || !script.isFile())
                    throw new IOException("Native Scid or its script is not installed");
                ProcessBuilder pb = new ProcessBuilder(executable.getPath(), script.getPath()).directory(dir);
                pb.environment().put("TCL_LIBRARY", new File(dir,"tcl8.6").getPath());
                if(android.os.Build.VERSION.SDK_INT>=26)pb.redirectError(new File("/dev/null"));
                active = new Worker(pb.start(), dir);
                start = true;
            }
            w = active;
        }
        try {
            if (start && !READY.equals(w.next())) throw new IOException("Scid startup failed");
            String request = Base64.encodeToString(fen.getBytes(StandardCharsets.UTF_8), Base64.NO_WRAP) + "\n";
            OutputStream out = w.process.getOutputStream();
            out.write(request.getBytes(StandardCharsets.US_ASCII));
            out.flush();
            return new String(Base64.decode(w.next(), Base64.DEFAULT), StandardCharsets.UTF_8);
        } catch (IOException | IllegalArgumentException e) {
            synchronized (lifecycle) { w.stop(); if (active == w) active = null; }
            throw new IOException("Historical game lookup failed", e);
        }
    }

    void close() {
        synchronized (lifecycle) {
            closed = true;
            if (active != null) { active.stop(); active = null; }
        }
    }
}
