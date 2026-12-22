package de.molli.picochess.original;

final class EngineRevisionProbe {
    public static void main(String[] args) {
        String a = EngineRevision.digest("oex:a:liba.so", "a", "1", "3", "/apple", "200", "100");
        String again = EngineRevision.digest("oex:a:liba.so", "a", "1", "3", "/apple", "200", "100");
        String updated = EngineRevision.digest("oex:a:liba.so", "a", "2", "3", "/apple", "200", "100");
        String moved = EngineRevision.digest("oex:a:liba.so", "a", "1", "3", "/another", "200", "100");
        if (!a.matches("[0-9a-f]{64}") || !a.equals(again) || a.equals(updated) || a.equals(moved)
                || EngineRevision.digest("a", "bc").equals(EngineRevision.digest("ab", "c"))) {
            throw new AssertionError("Invalid engine revision behavior");
        }
        System.out.println("PASS opaque stable engine revision; package update and executable path invalidate it");
    }
}
