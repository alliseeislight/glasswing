#!/usr/bin/env fish

# Sync wallpaper(s) into /var/cache/macos-lock for the SDDM macos-lock theme.
# SDDM reads /var/cache/macos-lock/login-background and login-background.kind.
# Fish-compatible: no heredocs.

set -g cache_dir /var/cache/macos-lock
set -g cache_bg "$cache_dir/login-background"
set -g cache_kind "$cache_dir/login-background.kind"
set -g cache_stamp "$cache_dir/login-background.stamp"
set -g default_wall_dir "$HOME/Pictures/wallpapers"
set -g poll_seconds 2

function usage
    echo "Usage:"
    echo "  sync-wallpaper.fish set <image-or-video>"
    echo "  sync-wallpaper.fish current <image-or-video>   # alias for set"
    echo "  sync-wallpaper.fish random [dir]"
    echo "  sync-wallpaper.fish watch [dir]                # poll dir, sync newest"
    echo "  sync-wallpaper.fish watch-file <path>          # poll file path/content changes"
    echo ""
    echo "Default dir: $default_wall_dir"
end

function ensure_cache_dir
    sudo mkdir -p "$cache_dir"
    sudo chmod 755 "$cache_dir"
end

function detect_kind --argument-names path
    set -l ext (string lower -- (path extension -- "$path" | string replace -r '^\.' ''))
    switch "$ext"
        case mp4 mkv webm mov avi m4v
            echo video
        case '*'
            echo image
    end
end

function sync_file --argument-names src
    if test -z "$src"
        echo "Missing source file" >&2
        return 1
    end
    if not test -f "$src"
        echo "Wallpaper file not found: $src" >&2
        return 1
    end

    set -l kind (detect_kind "$src")
    set -l stamp (date +%s%N)"|"(path resolve -- "$src")"|"(/usr/bin/stat -c '%Y:%s' -- "$src" 2>/dev/null)

    ensure_cache_dir
    sudo cp -f -- "$src" "$cache_bg"
    printf '%s\n' "$kind" | sudo tee "$cache_kind" >/dev/null
    printf '%s\n' "$stamp" | sudo tee "$cache_stamp" >/dev/null
    sudo chmod 644 "$cache_bg" "$cache_kind" "$cache_stamp"
    echo "Synced [$kind]: $src"
end

function newest_in_dir --argument-names dir
    # Pick most recently modified image/video in dir.
    set -l found (find "$dir" -maxdepth 1 -type f \( \
        -iname '*.jpg' -o -iname '*.jpeg' -o -iname '*.png' -o -iname '*.webp' -o -iname '*.bmp' -o \
        -iname '*.mp4' -o -iname '*.mkv' -o -iname '*.webm' -o -iname '*.mov' -o -iname '*.avi' -o -iname '*.m4v' \
        \) -printf '%T@	%p\n' 2>/dev/null | sort -nr | head -n 1 | cut -f2-)
    if test -n "$found"
        echo "$found"
    end
end

function random_in_dir --argument-names dir
    set -l files (find "$dir" -maxdepth 1 -type f \( \
        -iname '*.jpg' -o -iname '*.jpeg' -o -iname '*.png' -o -iname '*.webp' -o -iname '*.bmp' -o \
        -iname '*.mp4' -o -iname '*.mkv' -o -iname '*.webm' -o -iname '*.mov' -o -iname '*.avi' -o -iname '*.m4v' \
        \))
    if test (count $files) -gt 0
        set -l idx (random 1 (count $files))
        echo $files[$idx]
    end
end

set -l cmd $argv[1]
if test -z "$cmd"
    usage
    exit 1
end

switch "$cmd"
    case set current
        sync_file "$argv[2]"
    case random
        set -l dir "$argv[2]"
        if test -z "$dir"; set dir "$default_wall_dir"; end
        set -l pick (random_in_dir "$dir")
        if test -z "$pick"
            echo "No wallpapers found in $dir" >&2
            exit 1
        end
        sync_file "$pick"
    case watch
        set -l dir "$argv[2]"
        if test -z "$dir"; set dir "$default_wall_dir"; end
        if not test -d "$dir"
            echo "Directory not found: $dir" >&2
            exit 1
        end
        echo "Watching $dir for wallpaper changes (poll "$poll_seconds"s). Ctrl+C to stop."
        set -l last ""
        while true
            set -l pick (newest_in_dir "$dir")
            if test -n "$pick"
                set -l stamp (/usr/bin/stat -c '%Y:%s' -- "$pick" 2>/dev/null)
                set -l id "$pick|$stamp"
                if test "$id" != "$last"
                    if sync_file "$pick"
                        set last "$id"
                    end
                end
            end
            sleep $poll_seconds
        end
    case watch-file
        set -l file "$argv[2]"
        if test -z "$file"
            echo "Missing file to watch" >&2
            exit 1
        end
        echo "Watching $file for changes (poll "$poll_seconds"s). Ctrl+C to stop."
        set -l last ""
        while true
            if test -f "$file"
                set -l stamp (/usr/bin/stat -c '%Y:%s' -- "$file" 2>/dev/null)
                if test "$stamp" != "$last"
                    if sync_file "$file"
                        set last "$stamp"
                    end
                end
            end
            sleep $poll_seconds
        end
    case '*'
        usage
        exit 1
end
