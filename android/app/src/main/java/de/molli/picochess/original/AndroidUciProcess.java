package de.molli.picochess.original;

import java.io.*;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.HashSet;
import java.util.Set;
import android.content.Context;
import android.content.Intent;
import android.content.pm.PackageInfo;
import android.content.pm.PackageManager;
import android.os.Build;
import org.json.JSONArray;
import org.json.JSONObject;
import org.json.JSONException;

/** Native process I/O owned by the core service, never the main Activity thread. */
public final class AndroidUciProcess {
    public static final class Launcher {
        private final File executable, classic, working;
        private final AndroidGamesWorker games;
        private final OexCatalog catalog;
        private final Context context;
        private final EngineRevision.FileCache revisionCache = new EngineRevision.FileCache();
        String text(int id){return context.getString(id);}
        public boolean useGermanMessages(){
            return "de".equals(context.getResources().getConfiguration().getLocales().get(0).getLanguage());
        }
        private final Set<AndroidUciProcess> open = new HashSet<>();
        private boolean stopped;
        private final RetroFolders retroFolders;
        private final String secret;
        private RetroUciProcess retro;
        private boolean openingRetro;
        public Launcher(Context context, File executable, File working) throws IOException {
            this(context,executable,working,null);
        }
        public Launcher(Context context, File executable, File working, String secret) throws IOException {
            this.context = context.getApplicationContext();
            this.secret=secret;
            if(secret!=null)ArtworkSessionStore.retireAbandoned(this.context);
            this.retroFolders=new RetroFolders(this.context);
            this.executable = executable.getCanonicalFile();
            File candidate = new File(this.context.getApplicationInfo().nativeLibraryDir,
                                      "libpico_stockfish_classic.so").getCanonicalFile();
            this.classic = candidate.getParentFile().equals(this.executable.getParentFile())
                        && candidate.isFile() && candidate.canExecute() ? candidate : null;
            this.working = working;
            this.games=new AndroidGamesWorker(new File(this.context.getApplicationInfo().nativeLibraryDir,
                                                        "libpico_scid.so"), working);
            this.catalog = new OexCatalog(context.getApplicationContext());
        }
        public void markAppExit() throws IOException { AppExitNotice.mark(working,secret); }

        public String queryHistoricalGames(String directory, String fen) throws IOException {
            return games.query(directory, fen);
        }
        public String scanRetro() throws JSONException { return retroFolders.scan().json(); }

        public synchronized boolean toggleRetroArtwork(){
            return !stopped && retro!=null && retro.toggleArtwork();
        }

        public String providerPresetConfig(String provider) {
            return catalog.providerPresetConfig(provider);
        }
        public String viewerCapabilities(String provider) {
            return catalog.viewerCapabilities(provider);
        }
        public boolean viewerIsHeritage(String provider) {
            return catalog.viewerIsHeritage(provider);
        }
        public boolean viewerNeedsTelemetry(String provider) {
            return catalog.viewerNeedsTelemetry(provider);
        }
        public String viewerLevelConfig(String provider) {
            return catalog.viewerLevelConfig(provider);
        }

        public synchronized void toggleOexArtwork(String provider) {
            if(stopped||secret==null||provider==null||!provider.startsWith("oex:"))return;
            context.sendBroadcast(new Intent(EngineViewFeed.TOGGLE_ARTWORK)
                .setPackage(context.getPackageName())
                .putExtra("secret",secret).putExtra("provider",provider));
        }

        public RetroUciProcess openRetroEngine(String id, boolean artwork, boolean sound) throws IOException {
            if(secret==null||id==null||!id.matches("retro:[a-z0-9_]{1,48}"))
                throw new IOException("Unknown Android Retro engine");
            synchronized(this){
                if(stopped||openingRetro||(retro!=null&&retro.alive()))
                    throw new IOException("Another Android Retro engine is active");
                openingRetro=true;
            }
            try{
                String machine=id.substring("retro:".length());
                RetroFolders.Entry entry=retroFolders.scan().entries.get(machine);
                if(entry==null)throw new IOException("The configured folder does not contain this Retro ROM");
                synchronized(this){
                    if(stopped)throw new IOException("Android Retro is closing");
                    retro=new RetroUciProcess(retroFolders,entry,secret,artwork,sound,()->{});
                    retro.start();
                    return retro;
                }
            }finally{synchronized(this){openingRetro=false;}}
        }

        public synchronized boolean retroSessionPaused(){return retro!=null&&retro.sessionPaused();}
        public synchronized boolean requestRetroSessionPause(boolean paused){return retro!=null&&retro.requestSessionPause(paused);}

        public String bundledClassicPath() { return classic == null ? null : classic.getPath(); }

        public AndroidUciProcess openEngine(String path) throws IOException {
            File requested = new File(path).getCanonicalFile();
            String key = executable.equals(requested) ? "stockfish"
                       : classic != null && classic.equals(requested) ? "stockfish-classic" : null;
            if (key == null || !requested.canExecute()) {
                throw new IOException(text(R.string.uci_not_executable));
            }
            String revision = revisionFor(key, context.getPackageName(), requested, true);
            synchronized (this) {
                if (stopped || open.size() >= 4) throw new IOException(text(R.string.uci_limit));
                return start(requested, working, revision,null);
            }
        }
        public String scanOex() throws JSONException {
            return scanCatalog(catalog);
        }
        public String scanOexForLanguage(String language) throws JSONException {
            android.content.res.Configuration config =
                new android.content.res.Configuration(context.getResources().getConfiguration());
            config.setLocale("de".equals(language) ? java.util.Locale.GERMAN : java.util.Locale.ENGLISH);
            return scanCatalog(new OexCatalog(context.createConfigurationContext(config)));
        }
        private String scanCatalog(OexCatalog catalog) throws JSONException {
            JSONArray rows = new JSONArray();
            for (OexCatalog.Entry entry : catalog.scan()) {
                JSONObject item = new JSONObject();
                item.put("id", entry.id);
                item.put("name", entry.name);
                item.put("package", entry.pkg);
                if (entry.error != null) item.put("error", entry.error);
                rows.put(item);
            }
            return rows.toString();
        }
        /**
         * Opaque settings/cache revision for the selected installed executable.
         * Accepts an OEX catalogue ID, never a caller-supplied filename.
         * Does not hold the child-process lifecycle lock or start a process.
         */
        public String engineRevision(String id) throws IOException {
            return installedEngineRevision(id, false);
        }
        /** Prior metadata-only revision, used only to migrate matching saved
         * settings after the new UCI schema has been verified. */
        public String legacyEngineRevision(String id) throws IOException {
            return installedEngineRevision(id, true);
        }
        private String installedEngineRevision(String id, boolean legacy) throws IOException {
            final boolean bundled = id == null || "stockfish".equals(id) || "stockfish-classic".equals(id);
            final String key, pkg;
            final File binary;
            if (bundled) {
                key = id == null ? "stockfish" : id;
                pkg = context.getPackageName();
                binary = "stockfish-classic".equals(key) ? classic : executable;
                if (binary == null) throw new IOException(text(R.string.uci_not_executable));
            } else {
                if (id.length() > 385 || !id.matches("oex:[a-zA-Z0-9._]{1,255}:lib[A-Za-z0-9_][A-Za-z0-9_.+-]{0,117}\\.so")) {
                    throw new IOException(text(R.string.uci_oex_gone));
                }
                OexCatalog.Entry entry = requireOex(id);
                key = entry.id;
                pkg = entry.pkg;
                binary = entry.executable;
            }
            return revisionFor(key, pkg, binary, bundled, legacy);
        }
        private String revisionFor(String key, String pkg, File binary, boolean bundled) throws IOException {
            return revisionFor(key,pkg,binary,bundled,false);
        }
        private static long installedVersion(PackageInfo info) {
            return Build.VERSION.SDK_INT >= 28 ? info.getLongVersionCode() : info.versionCode;
        }
        private String revisionFor(String key, String pkg, File binary, boolean bundled, boolean legacy) throws IOException {
            try {
                PackageInfo installed = context.getPackageManager().getPackageInfo(pkg, 0);
                if (!bundled && (installed.applicationInfo == null ||
                        installed.applicationInfo.nativeLibraryDir == null ||
                        !new File(installed.applicationInfo.nativeLibraryDir).getCanonicalFile().equals(binary.getParentFile()))) {
                    throw new IOException(text(R.string.uci_oex_gone));
                }
                if (!binary.equals(binary.getCanonicalFile()) || !binary.isFile() || !binary.canExecute()) {
                    throw new IOException(text(bundled ? R.string.uci_not_executable : R.string.uci_oex_gone));
                }
                if (bundled) return EngineRevision.digest(key, pkg,
                    "stockfish-classic".equals(key) ? BuildConfig.CLASSIC_ENGINE_SHA256 : BuildConfig.BUNDLED_ENGINE_SHA256);
                long version = installedVersion(installed), updated = installed.lastUpdateTime;
                long size=binary.length(), modified=binary.lastModified();
                String metadata = EngineRevision.digest(key, pkg, Long.toString(version),
                        Long.toString(updated), binary.getPath(),
                        Long.toString(size), Long.toString(modified));
                if (legacy) return metadata;
                String revision=revisionCache.contentRevision(key,pkg,binary,metadata);
                // Reject an install/update racing the hash, including path changes.
                PackageInfo after=context.getPackageManager().getPackageInfo(pkg,0);
                if(installedVersion(after)!=version || after.lastUpdateTime!=updated ||
                    after.applicationInfo==null || after.applicationInfo.nativeLibraryDir==null ||
                    !new File(after.applicationInfo.nativeLibraryDir).getCanonicalFile().equals(binary.getParentFile()) ||
                    !binary.equals(binary.getCanonicalFile()) || !binary.isFile() || !binary.canExecute() ||
                    binary.length()!=size || binary.lastModified()!=modified)
                    throw new IOException(text(R.string.uci_oex_gone));
                return revision;
            } catch (PackageManager.NameNotFoundException | SecurityException ex) {
                throw new IOException(text(bundled ? R.string.uci_not_executable : R.string.uci_oex_gone), ex);
            }
        }
        private OexCatalog.Entry requireOex(String id) throws IOException {
            OexCatalog.Entry current = catalog.find(id);
            if (current == null || current.executable == null || current.error != null) {
                throw new IOException(current != null && current.error != null
                        ? current.error : text(R.string.uci_oex_gone));
            }
            return current;
        }
        public AndroidUciProcess openOexEngine(String id) throws IOException {
            // Binder/resource inspection must not hold the lifecycle lock:
            // a slow provider must not block stopAll or child-exit accounting.
            OexCatalog.Entry current = requireOex(id);
            String revision = revisionFor(current.id, current.pkg, current.executable, false);
            // Artwork negotiation is optional and generic, but never silently downgrade an advertised v2.
            OexCatalog.ViewerAssets viewer=catalog.viewerAssets(id);
            boolean authenticated=viewer!=null&&viewer.authVersion==2;
            if(authenticated&&!revision.equals(revisionFor(current.id,current.pkg,current.executable,false)))throw new IOException("Artwork provider changed during launch");
            // Resolve the installed, ABI-checked native file; no request path or shell.
            synchronized (this) {
                if (stopped || open.size() >= 4) throw new IOException(text(R.string.uci_limit));
                File isolatedWorking = new File(working, "oex-" + Integer.toHexString(id.hashCode()));
                if (!isolatedWorking.isDirectory() && !isolatedWorking.mkdirs()) {
                    throw new IOException(text(R.string.uci_no_work_dir));
                }
                ArtworkSessionStore artwork=null;
                if(authenticated&&secret!=null)try{artwork=ArtworkSessionStore.create(context,current.id,revision,secret);}catch(IOException unavailable){/* UCI-only remains available; v2 provider refuses artwork without lease. */}
                return start(current.executable, isolatedWorking, revision,artwork);
            }
        }
        private AndroidUciProcess start(File program, File directory, String revision,ArtworkSessionStore artwork) throws IOException {
            try{ProcessBuilder builder=new ProcessBuilder(program.getPath()).directory(directory);
                builder.environment().put("PICO_ARTWORK_HOST_V2","1");
                if(artwork!=null)artwork.attach(builder);
                Process child=builder.start();
                AndroidUciProcess handle=new AndroidUciProcess(child,this,revision,artwork);
                open.add(handle);return handle;
            }catch(IOException|RuntimeException failure){if(artwork!=null)artwork.revoke();throw failure;}
        }
        synchronized void forget(AndroidUciProcess process) { open.remove(process); }
        public void stopAll() {
            ArrayList<AndroidUciProcess> processes;
            RetroUciProcess external;
            synchronized (this) { stopped = true; processes = new ArrayList<>(open); external=retro; }
            games.close();
            if(external!=null)external.stop(true);
            for (AndroidUciProcess process : processes) process.stop(true);
        }
    }

    private final Process child;
    private final Launcher owner;
    private final String revision;
    private final ArtworkSessionStore artwork;
    private AndroidUciProcess(Process child, Launcher owner, String revision,ArtworkSessionStore artwork) {
        this.child = child;
        this.owner = owner;
        this.revision = revision;
        this.artwork=artwork;
    }
    public String artworkSessionId(){return artwork!=null&&artwork.live()?artwork.id:null;}
    public String engineRevision() { return revision; }
    public byte[] read(int fd) throws IOException {
        if (fd != 1 && fd != 2) throw new IOException(owner.text(R.string.uci_bad_channel));
        InputStream input = fd == 1 ? child.getInputStream() : child.getErrorStream();
        byte[] chunk = new byte[4096];
        int count = input.read(chunk);
        return count == -1 ? null : Arrays.copyOf(chunk, count);
    }
    public void writeUtf8(String command) throws IOException {
        byte[] bytes = command.getBytes(StandardCharsets.UTF_8);
        if (bytes.length > 65536) throw new IOException(owner.text(R.string.uci_too_long));
        OutputStream output = child.getOutputStream();
        output.write(bytes);
        output.flush();
    }
    public int waitForExit() throws InterruptedException {
        try { return child.waitFor(); } finally { if(artwork!=null)artwork.revoke();owner.forget(this); }
    }
    public void stop(boolean force) {
        if(artwork!=null)artwork.revoke();
        try {
            if (force && android.os.Build.VERSION.SDK_INT >= 26) child.destroyForcibly();
            else child.destroy();
        } catch (RuntimeException ignored) {}
    }
}
