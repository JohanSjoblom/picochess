#!/usr/bin/env python3

############################################################################
# molli:
# PicoChess engine wrapper for replay/analysis/guess play of games in pgn
# format
# Start with:
# "python3 pgn_engine.py"
#
############################################################################

import os
import sys
import queue
import threading
from audio_sync import AudioSync
import time
from typing import Any

import chess  # type: ignore
import chess.pgn  # type: ignore
import chess.engine  # type: ignore
import random

os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
import pygame  # noqa: E402
from pathlib import Path  # noqa: E402

###########################################################################################
# UCI Wrapper
###########################################################################################
abc = "abcdefgh"
nn = "12345678"

is_uci = False
uci_move = ""

log_file = "pgn_engine-log.txt"
log_file_pgn_info = "pgn_game_info.txt"

engine_name = "PGN Replay & Guess Engine V1.2"

game_started = False
line = ""

p_pgn_game_file = "games/last_game.pgn"
p_engine_path = "engines/mac_x86_64/a-stockf"
p_audio_comment = ""
p_audio_sync = False
p_audio_index = ""
sync = None
sync_attempted = False
runtime_audio_failed = False
p_game_sequence = "backward"  # possible values:  random, forward, backward
# Example local media: /path/to/games/game.pgn and /path/to/audio/commentary.mp3
flag_audio_playing = False
audio_started = False
p_think_time = 3
think_time = 0
max_guess = 0
move_counter = 0
max_moves = 0
game_counter = 0
max_games = 0
guess_ok = True
last_line = ""
last_fen_line = ""
j = 0
i = 0

move_list: list[str] = []
game_list: list[Any] = []
orig_game_list: list[Any] = []
pgn_file: Any = ""
loaded_pgn_key: Any = None
pgn_game = None
board = None
input_board = None
engine = None
info_handler = None
info_str = ""
fen = ""
l_continue = True
log: Any = None

try:
    log = open(log_file, "w")
except OSError:
    print("# Could not create log file")


def play_audio():
    global flag_audio_playing, audio_started

    """Speak out the sound part by using ogg123/play."""
    if not p_audio_comment:
        return

    if Path(p_audio_comment).is_file() and pygame.mixer.get_init():
        try:
            pygame.mixer.music.load(p_audio_comment)
            pygame.mixer.music.play()
            flag_audio_playing = True
            audio_started = True
            write_log("PGN commentary started on first move")
        except pygame.error as exc:
            write_log(f"Optional audio unavailable: {exc}")
    return


def print2(x):
    print(x)
    write_log(x)


def write_log(x):
    if log is not None:
        log.write("< %s\n" % x)
        log.flush()


def get_move():
    global move_counter
    global ponder_move
    global info_str

    move = ""
    uci_move = ""
    ponder_move = ""
    info_str = ""

    if is_uci and game_started:

        if "book.pgn" in p_pgn_game_file:
            # for book test return ABORT to notify that last move wasn't a book move
            uci_move = "ABORT"
            ponder_move = ""
        elif max_moves == 0 or move_counter > (max_moves - 1):
            # game over
            uci_move = "ABORT"
            ponder_move = ""
            info_str = "info depth 999 multipv 1 score cp 999"
        else:

            # get next move
            move_pgn = move_list[move_counter]
            move_counter = move_counter + 1
            # Do NOT: push the board here because it might be a wrong guess
            # Do NOT: board.push(chess.Move.from_uci(move_pgn))
            # push it in caller pub_move

            if log is not None:
                log.write("get pgn_move: %s\n" % str(move_pgn))
                log.write("new move_counter %s\n" % str(move_counter))

            if think_time > 0:
                move = ""
                ponder_move = ""

                info_str = "info depth 0"

            ponder_move = move  # molli: the ponder move for pico is the current engine move
            # else:
            # ponder_move = move_list[move_counter]

            if move_pgn == "0000" or move_pgn == "ABORT" or move_pgn == "":
                uci_move = "ABORT"
                ponder_move = ""
            else:
                uci_move = move_pgn

    return (uci_move, ponder_move, info_str)


def pub_move():
    global guess_ok
    global move_counter
    global info_str

    previous_move_counter = move_counter
    uci_move, ponder_move, info_str = get_move()

    if uci_move != "" and uci_move != "ABORT" and guess_ok:
        board.push(chess.Move.from_uci(uci_move))
    else:
        # Roll back only a ply fetched by get_move. End/book ABORT did
        # not fetch a ply; repeated terminal go must stay terminal.
        move_counter = previous_move_counter
        uci_move = "ABORT"
        ponder_move = ""

    if info_str != "":
        print2(info_str)

    # uci communication states to send 0000 instead of ABORT
    move_to_send = "0000" if uci_move == "ABORT" else uci_move
    if ponder_move:
        result_str = "bestmove " + move_to_send + " ponder " + ponder_move
    else:
        result_str = "bestmove " + move_to_send

    print2(result_str)

    if log is not None:
        log.write(info_str)
        log.write(result_str)
        log.write("\nready for next move!\n")
        log.flush()

    guess_ok = True


def get_orig_game_index(find_game):
    found = False
    orig_index = 0
    i = 0

    while not found:
        if orig_game_list[i].headers == find_game.headers:
            orig_index = i
            found = True
        i = i + 1

    return orig_index


def load_pgn_if_needed():
    global j, max_games, game_list, orig_game_list, game_counter, loaded_pgn_key
    global pgn_file, l_continue, think_time, game_started, fen
    think_time = p_think_time * 1000
    try:
        pgn_stat = os.stat(p_pgn_game_file)
        pgn_key = (p_pgn_game_file, pgn_stat.st_mtime_ns, pgn_stat.st_size)
    except OSError:
        pgn_key = None
    if pgn_key is not None and pgn_key == loaded_pgn_key:
        return
    # A different (or missing) PGN must not retain an earlier selected game.
    j = max_games = game_counter = 0
    game_list = []
    orig_game_list = []
    loaded_pgn_key = None
    game_started = False
    fen = ""
    l_continue = True
    try:
        pgn_file = open(p_pgn_game_file)
    except OSError:
        l_continue = False
        print2("# Error: opening file %s" % p_pgn_game_file)
    if l_continue:
        with pgn_file:
            while True:
                game = chess.pgn.read_game(pgn_file)
                if game is None:
                    break
                j += 1
                game_list.append(game)
        loaded_pgn_key = pgn_key
        max_games = len(game_list)
        if max_games == 0:
            l_continue = False
            print2("# Error: no games in file %s" % p_pgn_game_file)
    orig_game_list = game_list.copy()
    game_counter = max_games
    if log is not None:
        log.write("Game(s) from PGN file loaded.\n")
        log.write("max_games %s\n" % str(max_games))
        log.write("game_counter %s\n" % str(game_counter))
        log.flush()


def newgame():
    global game_started
    global board
    global input_board
    global move_list
    global move_counter
    global max_moves
    global pgn_game
    global game_list
    global game_counter
    global fen
    global flag_audio_playing, audio_started

    load_pgn_if_needed()
    if move_counter <= 1 and game_started and max_moves > 1 and fen == "":
        move_counter = 0
        board = get_start_pos(board)
        input_board = get_start_pos(input_board)
        return

    result = ""
    problem = ""
    event = ""
    white = ""
    black = ""
    white_elo = "?"
    black_elo = "?"
    orig_index = 0

    move_counter = 0
    max_moves = 0
    move_list = []

    if game_counter == 0:
        # reset list to all games
        game_counter = max_games
        game_list = orig_game_list.copy()

    # get game from remaining games by specified sequence
    if not l_continue:
        game_index = 0
    elif p_game_sequence == "random":
        game_index = int(random.randint(0, game_counter - 1))
    elif p_game_sequence == "forward":
        # each played game is removed from game_list, so the next one is always first
        game_index = 0
    elif p_game_sequence == "backward":
        game_index = game_counter - 1
    else:
        game_index = int(random.randint(0, game_counter - 1))

    if game_index < 0:
        game_index = 0

    if log is not None:
        log.write("game index: %s\n" % str(game_index))

    if l_continue:
        pgn_game = game_list[game_index]

        if "FEN" in pgn_game.headers:
            fen = pgn_game.headers["FEN"]
        else:
            fen = ""

        if "Event" in pgn_game.headers:
            event = pgn_game.headers["Event"]
        else:
            event = ""

        if "Black" in pgn_game.headers:
            black = pgn_game.headers["Black"]
        else:
            black = ""

        if "White" in pgn_game.headers:
            white = pgn_game.headers["White"]
            if "Mate in" in white:
                problem = white
            else:
                problem = ""
        else:
            white = ""
            problem = ""

        if "Result" in pgn_game.headers:
            result = pgn_game.headers["Result"]
        else:
            result = ""

        if "WhiteElo" in pgn_game.headers:
            white_elo = pgn_game.headers["WhiteElo"]
        else:
            white_elo = "?"

        if "BlackElo" in pgn_game.headers:
            black_elo = pgn_game.headers["BlackElo"]
        else:
            black_elo = "?"

        if log is not None:
            log.write("FEN: %s\n" % str(fen))
    # delete this game from current list
    if l_continue:
        del game_list[game_index]
        game_counter = game_counter - 1

    # create move list of the new game
    move_counter = 0
    max_moves = 0

    # create new game board
    board = get_start_pos(board)
    input_board = get_start_pos(input_board)

    i = 0
    if l_continue:
        for move in pgn_game.mainline_moves():  # molli: later mainline_moves() for python-chess 25
            i = i + 1
            move_list.append(move.uci())

    max_moves = i

    if log is not None:
        log.write("Next game no. from PGN: %s\n" % str(game_index))
        log.write("Number of moves: %s\n" % str(max_moves))
        log.flush()

    # log current pgn game infos for picochess control in main program

    try:
        log_p = open(log_file_pgn_info, "w")
    except OSError:
        log_p = None
        print("# Could not create user log file")

    game_started = True

    if audio_started and pygame.mixer.get_init():
        pygame.mixer.music.stop()
    audio_started = False
    flag_audio_playing = False

    if log_p is not None:

        if l_continue:
            orig_index = get_orig_game_index(pgn_game)

            if p_pgn_game_file == "games/last_game.pgn":
                event = "LastGame"
            elif "games/picochess_game_1.pgn" == p_pgn_game_file:
                event = "SaveGame_1"
            elif "games/picochess_game_2.pgn" == p_pgn_game_file:
                event = "SaveGame_2"
            elif "games/picochess_game_3.pgn" == p_pgn_game_file:
                event = "SaveGame_3"
            elif "PicoChess Game" in event:
                event = "PicoGame" + str(orig_index + 1)
            elif "Online" in event:
                event = "PicoOnlineGame" + str(orig_index + 1)
        else:
            event = "File-Error"

        log_p.write("PGN_GAME=%s\n" % event)
        log_p.flush()

        log_p.write("PGN_GAME_INDEX=%s\n" % str(orig_index + 1))
        log_p.flush()

        log_p.write("PGN_PROBLEM=%s\n" % problem)
        log_p.flush()

        log_p.write("PGN_White=%s\n" % white)
        log_p.flush()

        log_p.write("PGN_Black=%s\n" % black)
        log_p.flush()

        log_p.write("PGN_FEN=%s\n" % fen)
        log_p.flush()

        log_p.write("PGN_RESULT=%s\n" % result)
        log_p.flush()

        log_p.write("PGN_White_ELO=%s\n" % white_elo)
        log_p.flush()

        log_p.write("PGN_Black_ELO=%s\n" % black_elo)
        log_p.flush()


def push_uci_move(uci_move):
    if log is not None:
        log.write("Received an uci move: %s\n" % uci_move)
        log.flush()


def get_start_pos(board):
    if fen:
        board = chess.Board()
        board.set_fen(fen)
        return board
    else:
        board = chess.Board()
        return board


def set_move_counter_from_fen(last_move):
    global move_counter
    global board
    s_board = None

    current_move = ""
    found = False
    s_board = get_start_pos(s_board)

    count = 0

    while not (found) and count <= max_moves:
        fen1 = s_board.fen()
        fen2 = input_board.fen()
        if count == 0:
            current_move = ""
        else:
            current_move = move_list[count - 1]
        if log is not None:
            log.write("Input last move: %s\n" % str(last_move))
            log.write("Current search move: %s\n" % str(current_move))

        if fen1 == fen2 and str(last_move) == str(current_move):
            found = True

            if log is not None:
                log.write("Found FEN position in game\n")
                log.write("Old move_counter: %s\n" % str(move_counter))
                log.write("New move_counter: %s\n" % str(count))
                log.flush()
            move_counter = count
            board = input_board

        # Include the terminal board as a valid history position, without
        # indexing beyond the last recorded ply.
        if count == max_moves or found:
            break
        move = move_list[count]
        s_board.push(chess.Move.from_uci(move))
        count = count + 1

    return found


###############################################################
# Main program loop: process input string (line)
###############################################################

try:
    pygame.mixer.init()
except pygame.error as exc:
    write_log(f"Optional audio unavailable: {exc}")

commands = queue.Queue()


def read_commands():
    for raw in sys.stdin:
        commands.put(raw.rstrip("\r\n"))
    commands.put(None)


threading.Thread(target=read_commands, daemon=True, name="pgn-uci-stdin").start()


def sync_status(text):
    print2("info string AudioSync " + text)


def finish_sync_move():
    # Keep original move handler/order. A forced UCI stop uses the same legal
    # PGN move, never 0000 merely because a marker is not yet due.
    if sync is not None and sync.pending is not None:
        _, expected = sync.pending
        if expected != move_counter or not guess_ok or move_counter >= max_moves:
            sync.pending = None
            return
        if chess.Move.from_uci(move_list[move_counter]) not in board.legal_moves:
            sync.pending = None
            return
        sync.issued()
        pub_move()
        if move_counter >= max_moves:
            # Let original commentary finish normally; the next terminal go
            # or explicit stop/quit handles its lifecycle.
            sync_status("final PGN ply emitted")


def abandon_sync(reason, runtime=False):
    global sync, sync_attempted, runtime_audio_failed
    if sync is not None:
        sync.reset()
    sync = None
    sync_attempted = True
    runtime_audio_failed = runtime
    sync_status(
        "disabled: "
        + reason
        + ("; ordinary replay without restarting failed audio" if runtime else "; ordinary replay")
    )


while True:

    line = ""

    sys.stdout.flush()

    try:
        # Wait in small increments only while a synchronized go is pending.
        # Control commands are always processed before checking a due marker.
        try:
            line = commands.get(timeout=0.02 if sync is not None and sync.pending is not None else None)
        except queue.Empty:
            if sync is not None and sync.pending is not None:
                try:
                    if sync.due():
                        finish_sync_move()
                except Exception as exc:
                    # Audio unavailable/ended early must never deadlock UCI.
                    # Release the pending real move and visibly downgrade.
                    finish_sync_move()
                    abandon_sync(str(exc), runtime=True)
            continue
        if line is None:
            break
    except KeyboardInterrupt:  # XBoard sends Control-C characters, so these must be caught
        if not is_uci:
            pass  # Otherwise Python would quit.

    mstart_t = int(time.time())

    if line:
        if log is not None:
            log.write("*** " + line + "\n")
            log.flush()
        if line == "quit":
            if sync is not None:
                sync.reset()
            if flag_audio_playing:
                pygame.mixer.music.stop()

            if is_uci and p_pgn_game_file and pgn_file != "" and game_started:
                pgn_file.close()

                game_started = False
            is_uci = False
            sys.exit(0)
        elif line == "new":
            if sync is not None:
                sync.reset()
                sync = None
            sync_attempted = False
            runtime_audio_failed = False
            newgame()
        elif line == "uci":
            if sync is None and is_uci and game_started and audio_started and pygame.mixer.get_init():
                if flag_audio_playing:
                    if log is not None:
                        log.write("pause audio\n")
                        log.flush()
                    pygame.mixer.music.pause()
                    flag_audio_playing = False
                else:
                    pygame.mixer.music.unpause()
                    flag_audio_playing = True
                    if log is not None:
                        log.write("continue audio\n")
                        log.flush()

            is_uci = True

            print2("id name %s" % engine_name)
            print2("id author Molli")
            print2("option name pgn_game_file type string default games/last_game.pgn")
            print2("option name game_sequence type string default random")
            print2("option name pgn_audio_file type string default ")
            print2("option name pgn_audio_sync type check default false")
            print2("option name pgn_audio_index type string default ")
            print2("option name max_guess type spin default 0 min 0 max 10")
            print2("option name engine_path type string default engines/mac_x86_64/a-stockf")
            print2("option name think_time type spin default 3 min 0 max 60")
            print2("uciok")

        elif line == "ucinewgame":
            if sync is not None:
                sync.reset()
                sync = None
            sync_attempted = False
            runtime_audio_failed = False
            newgame()

        elif "position startpos moves" in line:
            mm = line.split()[3:]

            input_board = chess.Board()

            for mo in mm:  # get last move and set current position
                input_board.push(chess.Move.from_uci(mo))
                last_move = mo

            if log is not None:
                log.write("input move %s\n" % last_move)
                log.write("game_started %s\n" % game_started)
                log.flush()

            guess_ok = set_move_counter_from_fen(last_move)

            if game_started:
                push_uci_move(last_move)
            if sync is not None:
                sync.reposition(move_counter, confirmed=guess_ok)

        elif "position startpos" in line:
            input_board = chess.Board()
            move_counter = 0
            if p_audio_sync and game_started:
                board = get_start_pos(board)
                guess_ok = True
            if sync is not None:
                sync.reposition(move_counter, confirmed=guess_ok)
            # game_started = True

            if log is not None:
                log.write("position startpos ready\n")
                log.flush()

        elif "position fen" in line:
            # game_started = True
            if line == last_fen_line:
                if log is not None:
                    log.write("WARNING: input fen (double)")
                    log.flush()
            last_fen_line = line

            if line.split()[6] == "moves":  # Shredder FEN
                line = " ".join(line.split()[:6] + ["0", "1"] + line.split()[6:])
            ff = line.split()[2:8]
            mm = line.split()[9:]
            _fen = " ".join(ff)

            last_move = ""

            input_board = chess.Board(_fen)

            for mo in mm:  # get last move and set current position
                input_board.push(chess.Move.from_uci(mo))
                last_move = mo

            if log is not None:
                log.write("input move %s\n" % last_move)
                log.flush()

            if last_move != "":
                guess_ok = set_move_counter_from_fen(last_move)
                push_uci_move(last_move)
            elif p_audio_sync and game_started:
                # A bare FEN is authoritative only if it matches an exact PGN
                # history position (not a guessed unrelated board).
                trial = get_start_pos(None)
                guess_ok = False
                for index in range(len(move_list) + 1):
                    if trial.fen() == input_board.fen():
                        move_counter = index
                        board = input_board.copy()
                        guess_ok = True
                        break
                    if index < len(move_list):
                        trial.push_uci(move_list[index])
            if sync is not None:
                sync.reposition(move_counter, confirmed=guess_ok)

        elif line.startswith("setoption name pgn_audio_sync value "):
            p_audio_sync = line.partition(" value ")[2].strip().lower() == "true"
            sync_attempted = False
        elif line.startswith("setoption name pgn_audio_index value"):
            p_audio_index = line.partition(" value ")[2]
            sync_attempted = False
        elif "setoption name pgn_audio_file value" in line:
            p_audio_comment = line.partition(" value ")[2]
            print2("# pgn_audio_file: %s" % p_audio_comment)

        elif "setoption name pgn_game_file value" in line:
            p_pgn_game_file = line.partition(" value ")[2]
            print2("# pgn_game_file: %s" % p_pgn_game_file)

        elif "setoption name game_sequence value" in line:
            p_game_sequence = str(line.split()[4])
            print2("# game sequence: %s" % p_game_sequence)

        elif "setoption name engine_path value" in line:
            p_engine_path = line.partition(" value ")[2]
            print2("# engine_path: %s" % p_engine_path)

        elif "setoption name think_time value" in line:
            p_think_time = int(line.split()[4])
            print2("# think_time: %s" % p_think_time)

        elif "setoption name max_guess value" in line:
            max_guess = int(line.split()[4])
            print2("# max_guess: %s" % max_guess)

        elif line == "isready":
            load_pgn_if_needed()
            if is_uci:
                print2("id name %s" % engine_name)
                print2("readyok")

        elif "setboard" in line:
            pass

        elif line.startswith("go"):
            if p_audio_sync and not sync_attempted:
                sync_attempted = True
                try:
                    if not pygame.mixer.get_init():
                        raise ValueError("audio output unavailable")
                    sync = AudioSync(pygame.mixer.music)
                    sync.configure(p_audio_index, p_pgn_game_file, p_audio_comment, move_list, max_guess)
                    sync_status(f"validated {len(sync.markers)} markers")
                except Exception as exc:
                    abandon_sync(str(exc))
            if sync is not None and sync.markers is not None:
                if sync.pending is not None:
                    sync_status("ignored overlapping go; previous go still pending")
                    continue
                if sync.awaiting_catchup_confirmation:
                    sync_status("waiting for catchup board confirmation")
                    continue
                if move_counter >= max_moves:
                    # Actual PGN end only; don't decrement or replay final move.
                    print2("bestmove 0000")
                    continue
                if not guess_ok:
                    pub_move()
                    continue
                try:
                    if sync.begin(move_counter):
                        if sync.due():
                            finish_sync_move()
                        continue
                except Exception as exc:
                    abandon_sync(str(exc), runtime=True)
            if p_audio_comment and not audio_started and not runtime_audio_failed:
                play_audio()
            elif audio_started and not flag_audio_playing and pygame.mixer.get_init():
                pygame.mixer.music.unpause()
                flag_audio_playing = True
                write_log("PGN commentary resumed on next move")
            if think_time and move_counter > 0:
                time.sleep(think_time / 1000)
            pub_move()

        elif line == "force":
            if sync is not None and sync.pending is not None:
                finish_sync_move()
            elif is_uci:
                pub_move()

        elif line == "stop":
            if sync is not None:
                sync.pause()
                if sync.pending is not None:
                    sync_status("forced pending legal move by UCI stop")
                    finish_sync_move()
                continue
            # if pygame.mixer.music.get_busy():
            if flag_audio_playing:
                pygame.mixer.music.pause()
                flag_audio_playing = False

            if log is not None:
                log.write("Stop audio\n")
                log.flush()

        elif line == "?":
            print("move", uci_move)
            if log is not None:
                log.write("move %s\n" % uci_move)
                log.flush()
        else:
            if len(line) == 4 and is_uci and game_started:
                if line[0] in abc and line[2] in abc and line[1] in nn and line[3] in nn:
                    move = line
                    push_uci_move(move)  # just for testing
