// KranthiCamVCamHost.cpp
// Dedicated MTA worker thread hosting Windows 11 IMFVirtualCamera (MFCreateVirtualCamera).
// Called from KranthiCam.exe via Python ctypes so UI thread never blocks or deadlocks.

#include <windows.h>
#include <mfapi.h>
#include <mfvirtualcamera.h>
#include <wrl/client.h>

#include <atomic>
#include <condition_variable>
#include <mutex>
#include <string>
#include <thread>

#include "shared_frame.h"

using Microsoft::WRL::ComPtr;

namespace {
std::mutex g_mtx;
std::condition_variable g_cv;
std::thread g_worker;
bool g_running = false;
bool g_stopRequested = false;
bool g_startCompleted = false;
HRESULT g_lastHr = S_OK;

void WorkerProc(std::wstring friendlyName) {
    HRESULT hr = CoInitializeEx(nullptr, COINIT_MULTITHREADED);
    const bool comInit = SUCCEEDED(hr);
    bool mfInit = false;
    ComPtr<IMFVirtualCamera> vcam;

    if (comInit || hr == RPC_E_CHANGED_MODE) {
        hr = MFStartup(MF_VERSION);
        if (SUCCEEDED(hr)) {
            mfInit = true;
            hr = MFCreateVirtualCamera(
                MFVirtualCameraType_SoftwareCameraSource,
                MFVirtualCameraLifetime_Session,
                MFVirtualCameraAccess_CurrentUser,
                friendlyName.c_str(),
                KCAM_SOURCE_CLSID_STR,
                nullptr,
                0,
                &vcam
            );
            if (SUCCEEDED(hr) && vcam) {
                hr = vcam->Start(nullptr);
            }
        }
    }

    {
        std::lock_guard<std::mutex> lk(g_mtx);
        g_lastHr = hr;
        g_startCompleted = true;
        g_running = SUCCEEDED(hr);
    }
    g_cv.notify_all();

    if (SUCCEEDED(hr) && vcam) {
        std::unique_lock<std::mutex> lk(g_mtx);
        g_cv.wait(lk, [] { return g_stopRequested; });
        lk.unlock();

        vcam->Stop();
        vcam->Remove();
        vcam->Shutdown();
        vcam.Reset();
    }

    if (mfInit) MFShutdown();
    if (comInit) CoUninitialize();

    {
        std::lock_guard<std::mutex> lk(g_mtx);
        g_running = false;
    }
}
} // namespace

extern "C" {

__declspec(dllexport) int __stdcall kcam_vcam_start(const wchar_t* friendly_name) {
    {
        std::lock_guard<std::mutex> lk(g_mtx);
        if (g_running) return static_cast<int>(S_OK);
    }
    if (g_worker.joinable()) {
        g_worker.join();
    }

    std::wstring name = (friendly_name && friendly_name[0] != L'\0') ? friendly_name : KCAM_FRIENDLY_NAME;

    {
        std::lock_guard<std::mutex> lk(g_mtx);
        g_stopRequested = false;
        g_startCompleted = false;
        g_lastHr = E_PENDING;
    }

    g_worker = std::thread(WorkerProc, std::move(name));

    std::unique_lock<std::mutex> lk(g_mtx);
    g_cv.wait(lk, [] { return g_startCompleted; });
    return static_cast<int>(g_lastHr);
}

__declspec(dllexport) void __stdcall kcam_vcam_stop() {
    {
        std::lock_guard<std::mutex> lk(g_mtx);
        g_stopRequested = true;
    }
    g_cv.notify_all();
    if (g_worker.joinable()) {
        g_worker.join();
    }
}

__declspec(dllexport) int __stdcall kcam_vcam_get_last_hr() {
    std::lock_guard<std::mutex> lk(g_mtx);
    return static_cast<int>(g_lastHr);
}

} // extern "C"
