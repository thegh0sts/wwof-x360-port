// wwof - crash reports on Windows.
#pragma once

namespace wwof::crash {

// On an unhandled exception (or abort), writes logs\crash-<pid>.txt (exception, faulting
// address, host stack as module+offset) and logs\crash-<pid>.dmp (minidump) next to
// wwof.exe.
void Install();

}  // namespace wwof::crash
