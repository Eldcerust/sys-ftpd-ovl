#pragma once

// Minimal file logger for sys-ftpd-ovl.
//
// Output: sdmc:/config/sys-ftpd/logs/sys-ftpd-ovl.log
// Rotation: the active file is renamed to sys-ftpd-ovl.old.log once it reaches
// 256 KiB. Logging mounts/unmounts the SD card per write, so it is safe from
// every overlay callback and from main() before libtesla starts the overlay.

#include <switch.h>

#include <cerrno>
#include <cstdarg>
#include <cstdio>
#include <cstring>
#include <sys/stat.h>

namespace ovllog {

constexpr const char* kLogDir = "sdmc:/config/sys-ftpd/logs";
constexpr const char* kLogPath = "sdmc:/config/sys-ftpd/logs/sys-ftpd-ovl.log";
constexpr const char* kOldLogPath = "sdmc:/config/sys-ftpd/logs/sys-ftpd-ovl.old.log";
constexpr unsigned long long kMaxLogBytes = 256ULL * 1024ULL;

inline void ensureDirectories() {
    mkdir("sdmc:/config", 0777);
    mkdir("sdmc:/config/sys-ftpd", 0777);
    mkdir(kLogDir, 0777);
}

inline void rotateIfNeeded() {
    struct stat st {};
    if (stat(kLogPath, &st) == 0 &&
        static_cast<unsigned long long>(st.st_size) >= kMaxLogBytes) {
        remove(kOldLogPath);
        rename(kLogPath, kOldLogPath);
    }
}

inline unsigned long long uptimeMs() {
    // Switch system tick runs at 19.2 MHz: 19200 ticks per millisecond.
    return static_cast<unsigned long long>(svcGetSystemTick()) / 19200ULL;
}

inline void writef(const char* level, const char* fmt, va_list args) {
    static unsigned long long sequence = 0;

    char message[768];
    vsnprintf(message, sizeof(message), fmt, args);

    (void)fsdevMountSdmc();
    ensureDirectories();
    rotateIfNeeded();

    FILE* fp = fopen(kLogPath, "a");
    if (fp != nullptr) {
        sequence++;
        fprintf(fp, "[%llu][%llu][%s] %s\n",
                uptimeMs(), sequence, level, message);
        fflush(fp);
        fclose(fp);
    }

    (void)fsdevUnmountDevice("sdmc");
}

inline void info(const char* fmt, ...) {
    va_list args;
    va_start(args, fmt);
    writef("INFO", fmt, args);
    va_end(args);
}

inline void warn(const char* fmt, ...) {
    va_list args;
    va_start(args, fmt);
    writef("WARN", fmt, args);
    va_end(args);
}

inline void error(const char* fmt, ...) {
    va_list args;
    va_start(args, fmt);
    writef("ERROR", fmt, args);
    va_end(args);
}

} // namespace ovllog

#define OVL_LOG_INFO(fmt, ...)  ovllog::info(fmt, ##__VA_ARGS__)
#define OVL_LOG_WARN(fmt, ...)  ovllog::warn(fmt, ##__VA_ARGS__)
#define OVL_LOG_ERROR(fmt, ...) ovllog::error(fmt, ##__VA_ARGS__)
