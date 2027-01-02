# Run the official get_games.tcl in a pipe, with no second HTTP listener.
# Start exactly once in the official gamesdb directory using tcscid.
fconfigure stdout -encoding utf-8 -buffering line
fconfigure stderr -encoding utf-8 -buffering line
fconfigure stdin -encoding utf-8 -buffering line

# Wrap source only while bringing up Johan's original Wapp entry point.
# Its search, readonly DB setup and cleanup remain unchanged.
rename source pico_real_source
proc source {args} {
    if {$args eq [list wapp.tcl]} {
        uplevel 1 [list pico_real_source wapp.tcl]
        rename wapp-start pico_detached_wapp_start
        proc wapp-start {args} { pico_worker }
        return
    }
    tailcall pico_real_source {*}$args
}
rename puts pico_real_puts
proc puts {args} {
    # Never allow startup prose to be interpreted as a framed game result.
    if {[llength $args] == 1} {
        tailcall pico_real_puts stderr [lindex $args 0]
    }
    tailcall pico_real_puts {*}$args
}
proc pico_worker {} {
    pico_real_puts stdout PICO_SCID_READY
    while {[gets stdin frame] >= 0} {
        set result {{"data":[]}}
        if {[string length $frame] <= 512 &&
                ![catch {set fen [encoding convertfrom utf-8 [binary decode base64 -strict $frame]]}] &&
                [regexp {^[!-~ ]{1,160}$} $fen]} {
            if {[catch {set result [search $fen]} problem]} {
                puts stderr "PicoChess Scid search failed: $problem"
                set result {{"data":[]}}
            }
        }
        pico_real_puts stdout [binary encode base64 -maxlen 0 [encoding convertto utf-8 $result]]
    }
}

# Satisfy the original command-line shape without actually opening a socket.
set argc 2
set argv [list --server 0]
if {[catch {source get_games.tcl} problem options]} {
    puts stderr [dict get $options -errorinfo]
    exit 1
}
