// KranthiCamSource.cpp
// Native Windows 11 Media Foundation / Frame Server Virtual Camera Source (COM DLL)
// Exposes NV12 1280x720@30 and 1920x1080@30 streams readable by Windows Settings,
// WhatsApp Desktop, Windows Camera, Microsoft Teams, Zoom, Chrome, Discord, and OBS.

#include <windows.h>
#include <objbase.h>
#include <mfapi.h>
#include <mfidl.h>
#include <mferror.h>
#include <mfobjects.h>
#include <ks.h>
#include <ksmedia.h>
#include <ksproxy.h>
#include <wrl/client.h>

#include <algorithm>
#include <atomic>
#include <chrono>
#include <cstdint>
#include <cstring>
#include <mutex>
#include <string>
#include <vector>

#include "shared_frame.h"

using Microsoft::WRL::ComPtr;

// {E5B4A821-7C93-4F2D-9A14-8B3D2C1E4F01}
static constexpr GUID CLSID_KranthiCamSource = {
    0xe5b4a821, 0x7c93, 0x4f2d, { 0x9a, 0x14, 0x8b, 0x3d, 0x2c, 0x1e, 0x4f, 0x01 }
};

// Standard PINNAME_VIDEO_CAPTURE GUID {fb6c4281-0353-11d1-905f-0000c0cc16ba}
static constexpr GUID KCAM_PINNAME_VIDEO_CAPTURE = {
    0xfb6c4281, 0x0353, 0x11d1, { 0x90, 0x5f, 0x00, 0x00, 0xc0, 0xcc, 0x16, 0xba }
};

// Standard IKsControl IID {28F54685-06FD-11D2-B27A-00A0C9223196}
static constexpr GUID KCAM_IID_IKsControl = {
    0x28f54685, 0x06fd, 0x11d2, { 0xb2, 0x7a, 0x00, 0xa0, 0xc9, 0x22, 0x31, 0x96 }
};

static HMODULE g_hModule = nullptr;
static std::atomic<LONG> g_dllRefCount{ 0 };

// ============================================================================
// DLL-Global File-Backed Shared Memory Reader (survives FrameServer probe cycles)
// ============================================================================
class GlobalFrameReader {
public:
    bool ReadNV12(uint8_t* dst, uint32_t dstW, uint32_t dstH) {
        std::lock_guard<std::mutex> lock(m_mtx);
        if (!EnsureMappedLocked()) {
            return false;
        }

        const size_t neededBytes = static_cast<size_t>(dstW) * dstH * 3u / 2u;
        const auto* hdr = reinterpret_cast<const KranthiShmHeader*>(m_view);

        // Retry up to 4 times if Python is mid-write (odd seqlock or torn read)
        for (int attempt = 0; attempt < 4; ++attempt) {
            const uint32_t seq1 = hdr->frame_seq;
            MemoryBarrier();

            if (hdr->magic != KCAM_SHM_MAGIC || hdr->version != KCAM_SHM_VERSION || hdr->format != KCAM_FMT_NV12) {
                break;
            }
            if ((seq1 & 1u) != 0u) {
                Sleep(1);
                continue;
            }

            const uint32_t srcW = hdr->width;
            const uint32_t srcH = hdr->height;
            if (srcW == 0 || srcH == 0 || srcW > KCAM_MAX_W || srcH > KCAM_MAX_H || (srcW & 1u) || (srcH & 1u)) {
                break;
            }

            const uint64_t nowUs = CurrentEpochUs();
            if (hdr->timestamp_us == 0 || (nowUs > hdr->timestamp_us && (nowUs - hdr->timestamp_us) > 4000000ULL)) {
                m_hasCachedFrame = false;
                return false;
            }

            if (m_scratch.size() != neededBytes) {
                m_scratch.resize(neededBytes);
            }
            const uint8_t* srcData = reinterpret_cast<const uint8_t*>(m_view) + sizeof(KranthiShmHeader);
            if (srcW == dstW && srcH == dstH) {
                std::memcpy(m_scratch.data(), srcData, neededBytes);
            } else {
                ScaleNV12(srcData, srcW, srcH, m_scratch.data(), dstW, dstH);
            }

            MemoryBarrier();
            const uint32_t seq2 = hdr->frame_seq;
            if (seq1 == seq2) {
                m_lastGoodFrame = m_scratch;
                m_cachedW = dstW;
                m_cachedH = dstH;
                m_hasCachedFrame = true;
                std::memcpy(dst, m_lastGoodFrame.data(), neededBytes);
                return true;
            }
            Sleep(1);
        }

        // Write collision: repeat last valid frame instead of flashing standby slate
        if (m_hasCachedFrame && m_cachedW == dstW && m_cachedH == dstH && m_lastGoodFrame.size() == neededBytes) {
            std::memcpy(dst, m_lastGoodFrame.data(), neededBytes);
            return true;
        }
        return false;
    }

    void Close() {
        std::lock_guard<std::mutex> lock(m_mtx);
        m_hasCachedFrame = false;
        CloseLocked();
    }

    ~GlobalFrameReader() {
        Close();
    }

private:
    static uint64_t CurrentEpochUs() {
        FILETIME ft{};
        GetSystemTimeAsFileTime(&ft);
        ULARGE_INTEGER uli{};
        uli.LowPart = ft.dwLowDateTime;
        uli.HighPart = ft.dwHighDateTime;
        constexpr uint64_t EPOCH_DIFF_100NS = 116444736000000000ULL;
        if (uli.QuadPart <= EPOCH_DIFF_100NS) return 0;
        return (uli.QuadPart - EPOCH_DIFF_100NS) / 10ULL;
    }

    static void ScaleNV12(const uint8_t* src, uint32_t sw, uint32_t sh, uint8_t* dst, uint32_t dw, uint32_t dh) {
        for (uint32_t y = 0; y < dh; ++y) {
            const uint32_t sy = (y * sh) / dh;
            const uint8_t* sRow = src + static_cast<size_t>(sy) * sw;
            uint8_t* dRow = dst + static_cast<size_t>(y) * dw;
            for (uint32_t x = 0; x < dw; ++x) {
                dRow[x] = sRow[(x * sw) / dw];
            }
        }
        const uint8_t* srcUV = src + static_cast<size_t>(sw) * sh;
        uint8_t* dstUV = dst + static_cast<size_t>(dw) * dh;
        const uint32_t dh2 = dh / 2u;
        const uint32_t dw2 = dw / 2u;
        const uint32_t sh2 = sh / 2u;
        const uint32_t sw2 = sw / 2u;
        for (uint32_t y = 0; y < dh2; ++y) {
            const uint32_t sy = (y * sh2) / dh2;
            const uint8_t* sRow = srcUV + static_cast<size_t>(sy) * sw;
            uint8_t* dRow = dstUV + static_cast<size_t>(y) * dw;
            for (uint32_t x = 0; x < dw2; ++x) {
                const uint32_t sx = ((x * sw2) / dw2) * 2u;
                dRow[x * 2u]     = sRow[sx];
                dRow[x * 2u + 1] = sRow[sx + 1u];
            }
        }
    }

    bool EnsureMappedLocked() {
        if (m_view != nullptr) return true;
        m_file = CreateFileW(
            KCAM_SHM_FILE_PATH,
            GENERIC_READ,
            FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE,
            nullptr,
            OPEN_EXISTING,
            FILE_ATTRIBUTE_NORMAL,
            nullptr
        );
        if (m_file == INVALID_HANDLE_VALUE) {
            m_file = nullptr;
            return false;
        }
        LARGE_INTEGER fsize{};
        if (!GetFileSizeEx(m_file, &fsize) || static_cast<size_t>(fsize.QuadPart) < KCAM_SHM_TOTAL_BYTES) {
            CloseLocked();
            return false;
        }
        m_map = CreateFileMappingW(m_file, nullptr, PAGE_READONLY, 0, static_cast<DWORD>(KCAM_SHM_TOTAL_BYTES), nullptr);
        if (!m_map) {
            CloseLocked();
            return false;
        }
        m_view = MapViewOfFile(m_map, FILE_MAP_READ, 0, 0, KCAM_SHM_TOTAL_BYTES);
        if (!m_view) {
            CloseLocked();
            return false;
        }
        return true;
    }

    void CloseLocked() {
        if (m_view) { UnmapViewOfFile(m_view); m_view = nullptr; }
        if (m_map)  { CloseHandle(m_map); m_map = nullptr; }
        if (m_file) { CloseHandle(m_file); m_file = nullptr; }
    }

    std::mutex m_mtx;
    HANDLE m_file = nullptr;
    HANDLE m_map  = nullptr;
    void*  m_view = nullptr;
    std::vector<uint8_t> m_scratch;
    std::vector<uint8_t> m_lastGoodFrame;
    uint32_t m_cachedW = 0;
    uint32_t m_cachedH = 0;
    bool m_hasCachedFrame = false;
};

static GlobalFrameReader g_frameReader;

static void RenderStandbyNV12(uint8_t* dst, uint32_t w, uint32_t h, uint64_t frameCount) {
    // Dark studio slate in NV12 (Y = 24, U = 132, V = 124) with subtle moving accent line
    const size_t yBytes = static_cast<size_t>(w) * h;
    const size_t uvBytes = yBytes / 2u;
    std::memset(dst, 24, yBytes);
    uint8_t* uv = dst + yBytes;
    for (size_t i = 0; i < uvBytes; i += 2) {
        uv[i]     = 134; // U (cool dark slate)
        uv[i + 1] = 124; // V
    }

    // Center studio accent bar with subtle breathing animation
    const uint32_t barW = w / 3u;
    const uint32_t barH = 6u;
    const uint32_t x0 = (w - barW) / 2u;
    const uint32_t y0 = (h - barH) / 2u;
    const uint8_t pulse = static_cast<uint8_t>(110 + ((frameCount * 4u) % 90u));
    for (uint32_t y = y0; y < y0 + barH && y < h; ++y) {
        std::memset(dst + static_cast<size_t>(y) * w + x0, pulse, barW);
    }
    const uint32_t uvY0 = y0 / 2u;
    const uint32_t uvY1 = (y0 + barH) / 2u;
    for (uint32_t y = uvY0; y <= uvY1 && y < h / 2u; ++y) {
        for (uint32_t x = (x0 & ~1u); x < x0 + barW && x + 1u < w; x += 2u) {
            uv[static_cast<size_t>(y) * w + x]     = 200; // Blue accent U
            uv[static_cast<size_t>(y) * w + x + 1] = 105; // V
        }
    }
}

static HRESULT CreateNV12MediaType(uint32_t width, uint32_t height, uint32_t fps, IMFMediaType** ppType) {
    ComPtr<IMFMediaType> mt;
    HRESULT hr = MFCreateMediaType(&mt);
    if (FAILED(hr)) return hr;

    const uint32_t sampleSize = (width * height * 3u) / 2u;
    mt->SetGUID(MF_MT_MAJOR_TYPE, MFMediaType_Video);
    mt->SetGUID(MF_MT_SUBTYPE, MFVideoFormat_NV12);
    mt->SetUINT32(MF_MT_INTERLACE_MODE, MFVideoInterlace_Progressive);
    mt->SetUINT32(MF_MT_ALL_SAMPLES_INDEPENDENT, TRUE);
    mt->SetUINT32(MF_MT_FIXED_SIZE_SAMPLES, TRUE);
    mt->SetUINT32(MF_MT_SAMPLE_SIZE, sampleSize);
    mt->SetUINT32(MF_MT_DEFAULT_STRIDE, width);
    mt->SetUINT32(MF_MT_AVG_BITRATE, width * height * 12u * fps);
    MFSetAttributeSize(mt.Get(), MF_MT_FRAME_SIZE, width, height);
    MFSetAttributeRatio(mt.Get(), MF_MT_FRAME_RATE, fps, 1);
    MFSetAttributeRatio(mt.Get(), MF_MT_FRAME_RATE_RANGE_MIN, fps, 1);
    MFSetAttributeRatio(mt.Get(), MF_MT_FRAME_RATE_RANGE_MAX, fps, 1);
    MFSetAttributeRatio(mt.Get(), MF_MT_PIXEL_ASPECT_RATIO, 1, 1);

    *ppType = mt.Detach();
    return S_OK;
}

// ============================================================================
// IMFAttributes Delegation Base
// ============================================================================
template <typename BaseInterface>
class AttributesDelegate : public BaseInterface {
protected:
    ComPtr<IMFAttributes> m_attrs;

    HRESULT InitAttributes(UINT32 initialSize = 16) {
        return MFCreateAttributes(&m_attrs, initialSize);
    }

public:
    STDMETHODIMP GetItem(REFGUID k, PROPVARIANT* v) override { return m_attrs ? m_attrs->GetItem(k, v) : E_UNEXPECTED; }
    STDMETHODIMP GetItemType(REFGUID k, MF_ATTRIBUTE_TYPE* t) override { return m_attrs ? m_attrs->GetItemType(k, t) : E_UNEXPECTED; }
    STDMETHODIMP CompareItem(REFGUID k, REFPROPVARIANT v, BOOL* r) override { return m_attrs ? m_attrs->CompareItem(k, v, r) : E_UNEXPECTED; }
    STDMETHODIMP Compare(IMFAttributes* o, MF_ATTRIBUTES_MATCH_TYPE m, BOOL* r) override { return m_attrs ? m_attrs->Compare(o, m, r) : E_UNEXPECTED; }
    STDMETHODIMP GetUINT32(REFGUID k, UINT32* v) override { return m_attrs ? m_attrs->GetUINT32(k, v) : E_UNEXPECTED; }
    STDMETHODIMP GetUINT64(REFGUID k, UINT64* v) override { return m_attrs ? m_attrs->GetUINT64(k, v) : E_UNEXPECTED; }
    STDMETHODIMP GetDouble(REFGUID k, double* v) override { return m_attrs ? m_attrs->GetDouble(k, v) : E_UNEXPECTED; }
    STDMETHODIMP GetGUID(REFGUID k, GUID* v) override { return m_attrs ? m_attrs->GetGUID(k, v) : E_UNEXPECTED; }
    STDMETHODIMP GetStringLength(REFGUID k, UINT32* l) override { return m_attrs ? m_attrs->GetStringLength(k, l) : E_UNEXPECTED; }
    STDMETHODIMP GetString(REFGUID k, LPWSTR s, UINT32 c, UINT32* l) override { return m_attrs ? m_attrs->GetString(k, s, c, l) : E_UNEXPECTED; }
    STDMETHODIMP GetAllocatedString(REFGUID k, LPWSTR* s, UINT32* l) override { return m_attrs ? m_attrs->GetAllocatedString(k, s, l) : E_UNEXPECTED; }
    STDMETHODIMP GetBlobSize(REFGUID k, UINT32* s) override { return m_attrs ? m_attrs->GetBlobSize(k, s) : E_UNEXPECTED; }
    STDMETHODIMP GetBlob(REFGUID k, UINT8* b, UINT32 s, UINT32* r) override { return m_attrs ? m_attrs->GetBlob(k, b, s, r) : E_UNEXPECTED; }
    STDMETHODIMP GetAllocatedBlob(REFGUID k, UINT8** b, UINT32* s) override { return m_attrs ? m_attrs->GetAllocatedBlob(k, b, s) : E_UNEXPECTED; }
    STDMETHODIMP GetUnknown(REFGUID k, REFIID riid, LPVOID* p) override { return m_attrs ? m_attrs->GetUnknown(k, riid, p) : E_UNEXPECTED; }
    STDMETHODIMP SetItem(REFGUID k, REFPROPVARIANT v) override { return m_attrs ? m_attrs->SetItem(k, v) : E_UNEXPECTED; }
    STDMETHODIMP DeleteItem(REFGUID k) override { return m_attrs ? m_attrs->DeleteItem(k) : E_UNEXPECTED; }
    STDMETHODIMP DeleteAllItems() override { return m_attrs ? m_attrs->DeleteAllItems() : E_UNEXPECTED; }
    STDMETHODIMP SetUINT32(REFGUID k, UINT32 v) override { return m_attrs ? m_attrs->SetUINT32(k, v) : E_UNEXPECTED; }
    STDMETHODIMP SetUINT64(REFGUID k, UINT64 v) override { return m_attrs ? m_attrs->SetUINT64(k, v) : E_UNEXPECTED; }
    STDMETHODIMP SetDouble(REFGUID k, double v) override { return m_attrs ? m_attrs->SetDouble(k, v) : E_UNEXPECTED; }
    STDMETHODIMP SetGUID(REFGUID k, REFGUID v) override { return m_attrs ? m_attrs->SetGUID(k, v) : E_UNEXPECTED; }
    STDMETHODIMP SetString(REFGUID k, LPCWSTR v) override { return m_attrs ? m_attrs->SetString(k, v) : E_UNEXPECTED; }
    STDMETHODIMP SetBlob(REFGUID k, const UINT8* b, UINT32 s) override { return m_attrs ? m_attrs->SetBlob(k, b, s) : E_UNEXPECTED; }
    STDMETHODIMP SetUnknown(REFGUID k, IUnknown* u) override { return m_attrs ? m_attrs->SetUnknown(k, u) : E_UNEXPECTED; }
    STDMETHODIMP LockStore() override { return m_attrs ? m_attrs->LockStore() : E_UNEXPECTED; }
    STDMETHODIMP UnlockStore() override { return m_attrs ? m_attrs->UnlockStore() : E_UNEXPECTED; }
    STDMETHODIMP GetCount(UINT32* c) override { return m_attrs ? m_attrs->GetCount(c) : E_UNEXPECTED; }
    STDMETHODIMP GetItemByIndex(UINT32 i, GUID* k, PROPVARIANT* v) override { return m_attrs ? m_attrs->GetItemByIndex(i, k, v) : E_UNEXPECTED; }
    STDMETHODIMP CopyAllItems(IMFAttributes* d) override { return m_attrs ? m_attrs->CopyAllItems(d) : E_UNEXPECTED; }
};

class KranthiMediaSource;

// ============================================================================
// KranthiMediaStream (IMFMediaStream2 + IKsControl)
// ============================================================================
class KranthiMediaStream : public IMFMediaStream2, public IKsControl {
public:
    KranthiMediaStream() { g_dllRefCount.fetch_add(1); }
    ~KranthiMediaStream() { g_dllRefCount.fetch_sub(1); }

    HRESULT Initialize(IMFMediaSource* parentSource, IMFStreamDescriptor* streamDesc, IMFAttributes* streamAttrs) {
        m_source = parentSource;
        m_streamDesc = streamDesc;
        m_streamAttrs = streamAttrs;
        return MFCreateEventQueue(&m_eventQueue);
    }

    // IUnknown
    STDMETHODIMP QueryInterface(REFIID riid, void** ppv) override {
        if (!ppv) return E_POINTER;
        *ppv = nullptr;
        if (riid == __uuidof(IUnknown) || riid == __uuidof(IMFMediaEventGenerator) ||
            riid == __uuidof(IMFMediaStream) || riid == __uuidof(IMFMediaStream2)) {
            *ppv = static_cast<IMFMediaStream2*>(this);
        } else if (riid == KCAM_IID_IKsControl) {
            *ppv = static_cast<IKsControl*>(this);
        } else {
            return E_NOINTERFACE;
        }
        AddRef();
        return S_OK;
    }

    STDMETHODIMP_(ULONG) AddRef() override { return static_cast<ULONG>(m_refCount.fetch_add(1) + 1); }
    STDMETHODIMP_(ULONG) Release() override {
        LONG c = m_refCount.fetch_sub(1) - 1;
        if (c == 0) delete this;
        return static_cast<ULONG>(c);
    }

    // IMFMediaEventGenerator
    STDMETHODIMP GetEvent(DWORD dwFlags, IMFMediaEvent** ppEvent) override {
        std::lock_guard<std::mutex> lk(m_mtx);
        if (m_shutdown) return MF_E_SHUTDOWN;
        return m_eventQueue->GetEvent(dwFlags, ppEvent);
    }
    STDMETHODIMP BeginGetEvent(IMFAsyncCallback* pCallback, IUnknown* punkState) override {
        std::lock_guard<std::mutex> lk(m_mtx);
        if (m_shutdown) return MF_E_SHUTDOWN;
        return m_eventQueue->BeginGetEvent(pCallback, punkState);
    }
    STDMETHODIMP EndGetEvent(IMFAsyncResult* pResult, IMFMediaEvent** ppEvent) override {
        std::lock_guard<std::mutex> lk(m_mtx);
        if (m_shutdown) return MF_E_SHUTDOWN;
        return m_eventQueue->EndGetEvent(pResult, ppEvent);
    }
    STDMETHODIMP QueueEvent(MediaEventType met, REFGUID guidExtendedType, HRESULT hrStatus, const PROPVARIANT* pvValue) override {
        std::lock_guard<std::mutex> lk(m_mtx);
        if (m_shutdown) return MF_E_SHUTDOWN;
        return m_eventQueue->QueueEventParamVar(met, guidExtendedType, hrStatus, pvValue);
    }

    // IMFMediaStream
    STDMETHODIMP GetMediaSource(IMFMediaSource** ppMediaSource) override {
        if (!ppMediaSource) return E_POINTER;
        std::lock_guard<std::mutex> lk(m_mtx);
        if (m_shutdown || !m_source) return MF_E_SHUTDOWN;
        *ppMediaSource = m_source.Get();
        (*ppMediaSource)->AddRef();
        return S_OK;
    }

    STDMETHODIMP GetStreamDescriptor(IMFStreamDescriptor** ppStreamDescriptor) override {
        if (!ppStreamDescriptor) return E_POINTER;
        std::lock_guard<std::mutex> lk(m_mtx);
        if (m_shutdown || !m_streamDesc) return MF_E_SHUTDOWN;
        *ppStreamDescriptor = m_streamDesc.Get();
        (*ppStreamDescriptor)->AddRef();
        return S_OK;
    }

    STDMETHODIMP RequestSample(IUnknown* pToken) override {
        uint32_t outW = 1280u;
        uint32_t outH = 720u;
        uint64_t frameIdx = 0;

        {
            std::lock_guard<std::mutex> lk(m_mtx);
            if (m_shutdown) return MF_E_SHUTDOWN;
            if (m_state == MF_STREAM_STATE_STOPPED) return MF_E_INVALIDREQUEST;

            // Query currently negotiated NV12 frame dimensions
            ComPtr<IMFMediaTypeHandler> handler;
            ComPtr<IMFMediaType> curType;
            if (SUCCEEDED(m_streamDesc->GetMediaTypeHandler(&handler)) &&
                SUCCEEDED(handler->GetCurrentMediaType(&curType))) {
                UINT32 w = 0, h = 0;
                if (SUCCEEDED(MFGetAttributeSize(curType.Get(), MF_MT_FRAME_SIZE, &w, &h)) && w > 0 && h > 0) {
                    outW = w;
                    outH = h;
                }
            }
            frameIdx = m_frameCount++;
        }

        // Pace sample delivery at ~30 FPS (33.3 ms) outside lock
        const auto now = std::chrono::steady_clock::now();
        if (m_hasLastSampleTime) {
            const auto nextDue = m_lastSampleTp + std::chrono::milliseconds(33);
            if (now < nextDue) {
                const auto waitMs = std::chrono::duration_cast<std::chrono::milliseconds>(nextDue - now).count();
                if (waitMs > 0 && waitMs <= 40) {
                    Sleep(static_cast<DWORD>(waitMs));
                }
            }
        }
        m_lastSampleTp = std::chrono::steady_clock::now();
        m_hasLastSampleTime = true;

        const DWORD bufLen = static_cast<DWORD>((outW * outH * 3u) / 2u);
        ComPtr<IMFSample> sample;
        ComPtr<IMFMediaBuffer> buffer;
        HRESULT hr = MFCreateSample(&sample);
        if (FAILED(hr)) return hr;
        hr = MFCreateMemoryBuffer(bufLen, &buffer);
        if (FAILED(hr)) return hr;

        BYTE* pData = nullptr;
        hr = buffer->Lock(&pData, nullptr, nullptr);
        if (FAILED(hr)) return hr;

        if (!g_frameReader.ReadNV12(pData, outW, outH)) {
            RenderStandbyNV12(pData, outW, outH, frameIdx);
        }

        buffer->Unlock();
        buffer->SetCurrentLength(bufLen);
        sample->AddBuffer(buffer.Get());
        sample->SetSampleTime(MFGetSystemTime());
        sample->SetSampleDuration(333333LL); // 30 fps in 100-ns units
        sample->SetUINT32(MFSampleExtension_CleanPoint, TRUE);
        if (pToken) {
            sample->SetUnknown(MFSampleExtension_Token, pToken);
        }

        std::lock_guard<std::mutex> lk(m_mtx);
        if (m_shutdown) return MF_E_SHUTDOWN;
        return m_eventQueue->QueueEventParamUnk(MEMediaSample, GUID_NULL, S_OK, sample.Get());
    }

    // IMFMediaStream2
    STDMETHODIMP SetStreamState(MF_STREAM_STATE value) override {
        std::lock_guard<std::mutex> lk(m_mtx);
        if (m_shutdown) return MF_E_SHUTDOWN;
        if (m_state == value) return S_OK;
        m_state = value;
        if (value == MF_STREAM_STATE_RUNNING) {
            m_eventQueue->QueueEventParamVar(MEStreamStarted, GUID_NULL, S_OK, nullptr);
        } else if (value == MF_STREAM_STATE_PAUSED) {
            m_eventQueue->QueueEventParamVar(MEStreamPaused, GUID_NULL, S_OK, nullptr);
        } else {
            m_eventQueue->QueueEventParamVar(MEStreamStopped, GUID_NULL, S_OK, nullptr);
        }
        return S_OK;
    }

    STDMETHODIMP GetStreamState(MF_STREAM_STATE* value) override {
        if (!value) return E_POINTER;
        std::lock_guard<std::mutex> lk(m_mtx);
        if (m_shutdown) return MF_E_SHUTDOWN;
        *value = m_state;
        return S_OK;
    }

    // IKsControl
    STDMETHODIMP KsProperty(PKSPROPERTY, ULONG, LPVOID, ULONG, ULONG* BytesReturned) override {
        if (BytesReturned) *BytesReturned = 0;
        return HRESULT_FROM_WIN32(ERROR_SET_NOT_FOUND);
    }
    STDMETHODIMP KsMethod(PKSMETHOD, ULONG, LPVOID, ULONG, ULONG* BytesReturned) override {
        if (BytesReturned) *BytesReturned = 0;
        return HRESULT_FROM_WIN32(ERROR_SET_NOT_FOUND);
    }
    STDMETHODIMP KsEvent(PKSEVENT, ULONG, LPVOID, ULONG, ULONG* BytesReturned) override {
        if (BytesReturned) *BytesReturned = 0;
        return HRESULT_FROM_WIN32(ERROR_SET_NOT_FOUND);
    }

    // Internal control called by KranthiMediaSource
    HRESULT StartStream(const PROPVARIANT* pvarStart) {
        std::lock_guard<std::mutex> lk(m_mtx);
        if (m_shutdown) return MF_E_SHUTDOWN;
        m_state = MF_STREAM_STATE_RUNNING;
        m_hasLastSampleTime = false;
        return m_eventQueue->QueueEventParamVar(MEStreamStarted, GUID_NULL, S_OK, pvarStart);
    }

    HRESULT StopStream() {
        std::lock_guard<std::mutex> lk(m_mtx);
        if (m_shutdown) return MF_E_SHUTDOWN;
        m_state = MF_STREAM_STATE_STOPPED;
        return m_eventQueue->QueueEventParamVar(MEStreamStopped, GUID_NULL, S_OK, nullptr);
    }

    HRESULT PauseStream() {
        std::lock_guard<std::mutex> lk(m_mtx);
        if (m_shutdown) return MF_E_SHUTDOWN;
        m_state = MF_STREAM_STATE_PAUSED;
        return m_eventQueue->QueueEventParamVar(MEStreamPaused, GUID_NULL, S_OK, nullptr);
    }

    void ShutdownStream() {
        std::lock_guard<std::mutex> lk(m_mtx);
        if (m_shutdown) return;
        m_shutdown = true;
        if (m_eventQueue) m_eventQueue->Shutdown();
        m_source.Reset();
        m_streamDesc.Reset();
        m_streamAttrs.Reset();
    }

private:
    std::atomic<LONG> m_refCount{ 1 };
    std::mutex m_mtx;
    bool m_shutdown = false;
    MF_STREAM_STATE m_state = MF_STREAM_STATE_STOPPED;
    uint64_t m_frameCount = 0;
    bool m_hasLastSampleTime = false;
    std::chrono::steady_clock::time_point m_lastSampleTp{};

    ComPtr<IMFMediaSource> m_source;
    ComPtr<IMFStreamDescriptor> m_streamDesc;
    ComPtr<IMFAttributes> m_streamAttrs;
    ComPtr<IMFMediaEventQueue> m_eventQueue;
};

// ============================================================================
// KranthiMediaSource (IMFMediaSourceEx + IMFGetService + IKsControl)
// ============================================================================
class KranthiMediaSource : public IMFMediaSourceEx, public IMFGetService, public IKsControl {
public:
    KranthiMediaSource() { g_dllRefCount.fetch_add(1); }
    ~KranthiMediaSource() { g_dllRefCount.fetch_sub(1); }

    HRESULT Initialize(IMFAttributes* activatorAttrs) {
        HRESULT hr = MFCreateEventQueue(&m_eventQueue);
        if (FAILED(hr)) return hr;

        hr = MFCreateAttributes(&m_sourceAttrs, 16);
        if (FAILED(hr)) return hr;
        if (activatorAttrs) {
            activatorAttrs->CopyAllItems(m_sourceAttrs.Get());
        }
        m_sourceAttrs->SetGUID(MF_DEVSOURCE_ATTRIBUTE_SOURCE_TYPE, MF_DEVSOURCE_ATTRIBUTE_SOURCE_TYPE_VIDCAP_GUID);
        m_sourceAttrs->SetString(MF_DEVSOURCE_ATTRIBUTE_FRIENDLY_NAME, KCAM_FRIENDLY_NAME);

        // Expose NV12 720p30 (default) and 1080p30
        ComPtr<IMFMediaType> mt720, mt1080;
        hr = CreateNV12MediaType(1280, 720, 30, &mt720);
        if (FAILED(hr)) return hr;
        hr = CreateNV12MediaType(1920, 1080, 30, &mt1080);
        if (FAILED(hr)) return hr;

        IMFMediaType* types[2] = { mt720.Get(), mt1080.Get() };
        ComPtr<IMFStreamDescriptor> sd;
        hr = MFCreateStreamDescriptor(0, 2, types, &sd);
        if (FAILED(hr)) return hr;

        ComPtr<IMFMediaTypeHandler> handler;
        hr = sd->GetMediaTypeHandler(&handler);
        if (FAILED(hr)) return hr;
        hr = handler->SetCurrentMediaType(mt720.Get());
        if (FAILED(hr)) return hr;

        // Mandatory Windows Frame Server stream attributes
        sd->SetUINT32(MF_DEVICESTREAM_STREAM_ID, 0);
        sd->SetGUID(MF_DEVICESTREAM_STREAM_CATEGORY, KCAM_PINNAME_VIDEO_CAPTURE);
        sd->SetUINT32(MF_DEVICESTREAM_FRAMESERVER_SHARED, 1);
        sd->SetUINT32(MF_DEVICESTREAM_ATTRIBUTE_FRAMESOURCE_TYPES, 0x0001u); // MFFrameSourceTypes_Color

        hr = MFCreateAttributes(&m_streamAttrs, 8);
        if (FAILED(hr)) return hr;
        sd->CopyAllItems(m_streamAttrs.Get());

        IMFStreamDescriptor* sds[1] = { sd.Get() };
        hr = MFCreatePresentationDescriptor(1, sds, &m_presDesc);
        if (FAILED(hr)) return hr;
        hr = m_presDesc->SelectStream(0);
        if (FAILED(hr)) return hr;

        m_stream.Attach(new KranthiMediaStream());
        return m_stream->Initialize(this, sd.Get(), m_streamAttrs.Get());
    }

    // IUnknown
    STDMETHODIMP QueryInterface(REFIID riid, void** ppv) override {
        if (!ppv) return E_POINTER;
        *ppv = nullptr;
        if (riid == __uuidof(IUnknown) || riid == __uuidof(IMFMediaEventGenerator) ||
            riid == __uuidof(IMFMediaSource) || riid == __uuidof(IMFMediaSourceEx)) {
            *ppv = static_cast<IMFMediaSourceEx*>(this);
        } else if (riid == __uuidof(IMFGetService)) {
            *ppv = static_cast<IMFGetService*>(this);
        } else if (riid == KCAM_IID_IKsControl) {
            *ppv = static_cast<IKsControl*>(this);
        } else {
            return E_NOINTERFACE;
        }
        AddRef();
        return S_OK;
    }

    STDMETHODIMP_(ULONG) AddRef() override { return static_cast<ULONG>(m_refCount.fetch_add(1) + 1); }
    STDMETHODIMP_(ULONG) Release() override {
        LONG c = m_refCount.fetch_sub(1) - 1;
        if (c == 0) delete this;
        return static_cast<ULONG>(c);
    }

    // IMFMediaEventGenerator
    STDMETHODIMP GetEvent(DWORD dwFlags, IMFMediaEvent** ppEvent) override {
        std::lock_guard<std::mutex> lk(m_mtx);
        if (m_shutdown) return MF_E_SHUTDOWN;
        return m_eventQueue->GetEvent(dwFlags, ppEvent);
    }
    STDMETHODIMP BeginGetEvent(IMFAsyncCallback* pCallback, IUnknown* punkState) override {
        std::lock_guard<std::mutex> lk(m_mtx);
        if (m_shutdown) return MF_E_SHUTDOWN;
        return m_eventQueue->BeginGetEvent(pCallback, punkState);
    }
    STDMETHODIMP EndGetEvent(IMFAsyncResult* pResult, IMFMediaEvent** ppEvent) override {
        std::lock_guard<std::mutex> lk(m_mtx);
        if (m_shutdown) return MF_E_SHUTDOWN;
        return m_eventQueue->EndGetEvent(pResult, ppEvent);
    }
    STDMETHODIMP QueueEvent(MediaEventType met, REFGUID guidExtendedType, HRESULT hrStatus, const PROPVARIANT* pvValue) override {
        std::lock_guard<std::mutex> lk(m_mtx);
        if (m_shutdown) return MF_E_SHUTDOWN;
        return m_eventQueue->QueueEventParamVar(met, guidExtendedType, hrStatus, pvValue);
    }

    // IMFMediaSource
    STDMETHODIMP GetCharacteristics(DWORD* pdwCharacteristics) override {
        if (!pdwCharacteristics) return E_POINTER;
        std::lock_guard<std::mutex> lk(m_mtx);
        if (m_shutdown) return MF_E_SHUTDOWN;
        *pdwCharacteristics = MFMEDIASOURCE_IS_LIVE;
        return S_OK;
    }

    STDMETHODIMP CreatePresentationDescriptor(IMFPresentationDescriptor** ppPresentationDescriptor) override {
        if (!ppPresentationDescriptor) return E_POINTER;
        std::lock_guard<std::mutex> lk(m_mtx);
        if (m_shutdown || !m_presDesc) return MF_E_SHUTDOWN;
        return m_presDesc->Clone(ppPresentationDescriptor);
    }

    STDMETHODIMP Start(IMFPresentationDescriptor* pPresDesc, const GUID* pguidTimeFormat, const PROPVARIANT* pvarStartPos) override {
        if (!pPresDesc || !pvarStartPos) return E_INVALIDARG;
        if (pguidTimeFormat && *pguidTimeFormat != GUID_NULL) return MF_E_UNSUPPORTED_TIME_FORMAT;

        std::lock_guard<std::mutex> lk(m_mtx);
        if (m_shutdown) return MF_E_SHUTDOWN;

        BOOL selected = FALSE;
        ComPtr<IMFStreamDescriptor> sd;
        HRESULT hr = pPresDesc->GetStreamDescriptorByIndex(0, &selected, &sd);
        if (FAILED(hr)) return hr;

        // Propagate negotiated media type from caller's presentation descriptor if changed
        if (selected && sd) {
            ComPtr<IMFMediaTypeHandler> callerHandler, localHandler;
            ComPtr<IMFMediaType> callerMt;
            ComPtr<IMFStreamDescriptor> localSd;
            if (SUCCEEDED(sd->GetMediaTypeHandler(&callerHandler)) &&
                SUCCEEDED(callerHandler->GetCurrentMediaType(&callerMt)) &&
                SUCCEEDED(m_stream->GetStreamDescriptor(&localSd)) &&
                SUCCEEDED(localSd->GetMediaTypeHandler(&localHandler))) {
                localHandler->SetCurrentMediaType(callerMt.Get());
            }
        }

        if (selected) {
            MediaEventType streamEvt = m_startedOnce ? MEUpdatedStream : MENewStream;
            m_startedOnce = true;
            m_eventQueue->QueueEventParamUnk(streamEvt, GUID_NULL, S_OK, static_cast<IMFMediaStream*>(m_stream.Get()));
            m_stream->StartStream(pvarStartPos);
        }

        return m_eventQueue->QueueEventParamVar(MESourceStarted, GUID_NULL, S_OK, pvarStartPos);
    }

    STDMETHODIMP Stop() override {
        std::lock_guard<std::mutex> lk(m_mtx);
        if (m_shutdown) return MF_E_SHUTDOWN;
        if (m_stream) m_stream->StopStream();
        return m_eventQueue->QueueEventParamVar(MESourceStopped, GUID_NULL, S_OK, nullptr);
    }

    STDMETHODIMP Pause() override {
        std::lock_guard<std::mutex> lk(m_mtx);
        if (m_shutdown) return MF_E_SHUTDOWN;
        if (m_stream) m_stream->PauseStream();
        return m_eventQueue->QueueEventParamVar(MESourcePaused, GUID_NULL, S_OK, nullptr);
    }

    STDMETHODIMP Shutdown() override {
        std::lock_guard<std::mutex> lk(m_mtx);
        if (m_shutdown) return S_OK;
        m_shutdown = true;
        if (m_stream) m_stream->ShutdownStream();
        if (m_eventQueue) m_eventQueue->Shutdown();
        m_stream.Reset();
        m_presDesc.Reset();
        m_sourceAttrs.Reset();
        m_streamAttrs.Reset();
        return S_OK;
    }

    // IMFMediaSourceEx
    STDMETHODIMP GetSourceAttributes(IMFAttributes** ppAttributes) override {
        if (!ppAttributes) return E_POINTER;
        std::lock_guard<std::mutex> lk(m_mtx);
        if (m_shutdown || !m_sourceAttrs) return MF_E_SHUTDOWN;
        *ppAttributes = m_sourceAttrs.Get();
        (*ppAttributes)->AddRef();
        return S_OK;
    }

    STDMETHODIMP GetStreamAttributes(DWORD dwStreamIdentifier, IMFAttributes** ppAttributes) override {
        if (!ppAttributes) return E_POINTER;
        if (dwStreamIdentifier != 0) return MF_E_INVALIDSTREAMNUMBER;
        std::lock_guard<std::mutex> lk(m_mtx);
        if (m_shutdown || !m_streamAttrs) return MF_E_SHUTDOWN;
        *ppAttributes = m_streamAttrs.Get();
        (*ppAttributes)->AddRef();
        return S_OK;
    }

    STDMETHODIMP SetD3DManager(IUnknown*) override {
        // CPU-backed MFCreateMemoryBuffer path works across both GPU (Windows Camera / WhatsApp)
        // and D3D-less environments (Chrome / Edge / Teams / Zoom).
        return E_NOTIMPL;
    }

    // IMFGetService
    STDMETHODIMP GetService(REFGUID, REFIID riid, LPVOID* ppvObject) override {
        if (!ppvObject) return E_POINTER;
        *ppvObject = nullptr;
        if (riid == KCAM_IID_IKsControl) {
            return QueryInterface(riid, ppvObject);
        }
        return MF_E_UNSUPPORTED_SERVICE;
    }

    // IKsControl
    STDMETHODIMP KsProperty(PKSPROPERTY, ULONG, LPVOID, ULONG, ULONG* BytesReturned) override {
        if (BytesReturned) *BytesReturned = 0;
        return HRESULT_FROM_WIN32(ERROR_SET_NOT_FOUND);
    }
    STDMETHODIMP KsMethod(PKSMETHOD, ULONG, LPVOID, ULONG, ULONG* BytesReturned) override {
        if (BytesReturned) *BytesReturned = 0;
        return HRESULT_FROM_WIN32(ERROR_SET_NOT_FOUND);
    }
    STDMETHODIMP KsEvent(PKSEVENT, ULONG, LPVOID, ULONG, ULONG* BytesReturned) override {
        if (BytesReturned) *BytesReturned = 0;
        return HRESULT_FROM_WIN32(ERROR_SET_NOT_FOUND);
    }

private:
    std::atomic<LONG> m_refCount{ 1 };
    std::mutex m_mtx;
    bool m_shutdown = false;
    bool m_startedOnce = false;

    ComPtr<IMFMediaEventQueue> m_eventQueue;
    ComPtr<IMFAttributes> m_sourceAttrs;
    ComPtr<IMFAttributes> m_streamAttrs;
    ComPtr<IMFPresentationDescriptor> m_presDesc;
    ComPtr<KranthiMediaStream> m_stream;
};

// ============================================================================
// KranthiActivator (IMFActivate — entry point invoked by Windows Frame Server)
// ============================================================================
class KranthiActivator : public AttributesDelegate<IMFActivate> {
public:
    KranthiActivator() {
        g_dllRefCount.fetch_add(1);
        InitAttributes(16);
    }
    ~KranthiActivator() {
        g_dllRefCount.fetch_sub(1);
    }

    STDMETHODIMP QueryInterface(REFIID riid, void** ppv) override {
        if (!ppv) return E_POINTER;
        *ppv = nullptr;
        if (riid == __uuidof(IUnknown) || riid == __uuidof(IMFAttributes) || riid == __uuidof(IMFActivate)) {
            *ppv = static_cast<IMFActivate*>(this);
            AddRef();
            return S_OK;
        }
        return E_NOINTERFACE;
    }

    STDMETHODIMP_(ULONG) AddRef() override { return static_cast<ULONG>(m_refCount.fetch_add(1) + 1); }
    STDMETHODIMP_(ULONG) Release() override {
        LONG c = m_refCount.fetch_sub(1) - 1;
        if (c == 0) delete this;
        return static_cast<ULONG>(c);
    }

    STDMETHODIMP ActivateObject(REFIID riid, void** ppv) override {
        if (!ppv) return E_POINTER;
        *ppv = nullptr;
        std::lock_guard<std::mutex> lk(m_mtx);
        if (!m_source) {
            ComPtr<KranthiMediaSource> src;
            src.Attach(new KranthiMediaSource());
            HRESULT hr = src->Initialize(m_attrs.Get());
            if (FAILED(hr)) return hr;
            m_source = src;
        }
        return m_source->QueryInterface(riid, ppv);
    }

    STDMETHODIMP ShutdownObject() override {
        std::lock_guard<std::mutex> lk(m_mtx);
        if (m_source) {
            m_source->Shutdown();
            m_source.Reset();
        }
        return S_OK;
    }

    STDMETHODIMP DetachObject() override {
        std::lock_guard<std::mutex> lk(m_mtx);
        m_source.Reset();
        return S_OK;
    }

private:
    std::atomic<LONG> m_refCount{ 1 };
    std::mutex m_mtx;
    ComPtr<KranthiMediaSource> m_source;
};

// ============================================================================
// Standard COM ClassFactory & DLL Exports
// ============================================================================
class KranthiClassFactory : public IClassFactory {
public:
    KranthiClassFactory() { g_dllRefCount.fetch_add(1); }
    ~KranthiClassFactory() { g_dllRefCount.fetch_sub(1); }

    STDMETHODIMP QueryInterface(REFIID riid, void** ppv) override {
        if (!ppv) return E_POINTER;
        *ppv = nullptr;
        if (riid == __uuidof(IUnknown) || riid == __uuidof(IClassFactory)) {
            *ppv = static_cast<IClassFactory*>(this);
            AddRef();
            return S_OK;
        }
        return E_NOINTERFACE;
    }
    STDMETHODIMP_(ULONG) AddRef() override { return static_cast<ULONG>(m_refCount.fetch_add(1) + 1); }
    STDMETHODIMP_(ULONG) Release() override {
        LONG c = m_refCount.fetch_sub(1) - 1;
        if (c == 0) delete this;
        return static_cast<ULONG>(c);
    }

    STDMETHODIMP CreateInstance(IUnknown* pUnkOuter, REFIID riid, void** ppv) override {
        if (pUnkOuter) return CLASS_E_NOAGGREGATION;
        if (!ppv) return E_POINTER;
        *ppv = nullptr;

        if (riid == __uuidof(IMFMediaSource) || riid == __uuidof(IMFMediaSourceEx)) {
            ComPtr<KranthiMediaSource> src;
            src.Attach(new KranthiMediaSource());
            HRESULT hr = src->Initialize(nullptr);
            if (FAILED(hr)) return hr;
            return src->QueryInterface(riid, ppv);
        }

        ComPtr<KranthiActivator> act;
        act.Attach(new KranthiActivator());
        return act->QueryInterface(riid, ppv);
    }

    STDMETHODIMP LockServer(BOOL fLock) override {
        if (fLock) g_dllRefCount.fetch_add(1);
        else g_dllRefCount.fetch_sub(1);
        return S_OK;
    }

private:
    std::atomic<LONG> m_refCount{ 1 };
};

BOOL APIENTRY DllMain(HMODULE hModule, DWORD reason, LPVOID) {
    if (reason == DLL_PROCESS_ATTACH) {
        g_hModule = hModule;
        DisableThreadLibraryCalls(hModule);
    } else if (reason == DLL_PROCESS_DETACH) {
        g_frameReader.Close();
    }
    return TRUE;
}

STDAPI DllCanUnloadNow() {
    return (g_dllRefCount.load() == 0) ? S_OK : S_FALSE;
}

STDAPI DllGetClassObject(REFCLSID rclsid, REFIID riid, void** ppv) {
    if (!ppv) return E_POINTER;
    *ppv = nullptr;
    if (!IsEqualCLSID(rclsid, CLSID_KranthiCamSource)) {
        return CLASS_E_CLASSNOTAVAILABLE;
    }
    ComPtr<KranthiClassFactory> factory;
    factory.Attach(new KranthiClassFactory());
    return factory->QueryInterface(riid, ppv);
}

STDAPI DllRegisterServer() {
    wchar_t dllPath[MAX_PATH] = {};
    if (GetModuleFileNameW(g_hModule, dllPath, MAX_PATH) == 0) {
        return HRESULT_FROM_WIN32(GetLastError());
    }

    const std::wstring clsidKey = std::wstring(L"SOFTWARE\\Classes\\CLSID\\") + KCAM_SOURCE_CLSID_STR;
    const std::wstring inprocKey = clsidKey + L"\\InprocServer32";

    HKEY hKey = nullptr;
    LONG rc = RegCreateKeyExW(HKEY_LOCAL_MACHINE, clsidKey.c_str(), 0, nullptr, 0, KEY_WRITE, nullptr, &hKey, nullptr);
    if (rc != ERROR_SUCCESS) return HRESULT_FROM_WIN32(rc);
    RegSetValueExW(hKey, nullptr, 0, REG_SZ, reinterpret_cast<const BYTE*>(KCAM_FRIENDLY_NAME),
                   static_cast<DWORD>((wcslen(KCAM_FRIENDLY_NAME) + 1) * sizeof(wchar_t)));
    RegCloseKey(hKey);

    rc = RegCreateKeyExW(HKEY_LOCAL_MACHINE, inprocKey.c_str(), 0, nullptr, 0, KEY_WRITE, nullptr, &hKey, nullptr);
    if (rc != ERROR_SUCCESS) return HRESULT_FROM_WIN32(rc);
    RegSetValueExW(hKey, nullptr, 0, REG_SZ, reinterpret_cast<const BYTE*>(dllPath),
                   static_cast<DWORD>((wcslen(dllPath) + 1) * sizeof(wchar_t)));
    const wchar_t threadingModel[] = L"Both";
    RegSetValueExW(hKey, L"ThreadingModel", 0, REG_SZ, reinterpret_cast<const BYTE*>(threadingModel),
                   sizeof(threadingModel));
    RegCloseKey(hKey);
    return S_OK;
}

STDAPI DllUnregisterServer() {
    const std::wstring clsidKey = std::wstring(L"SOFTWARE\\Classes\\CLSID\\") + KCAM_SOURCE_CLSID_STR;
    LONG rc = RegDeleteTreeW(HKEY_LOCAL_MACHINE, clsidKey.c_str());
    if (rc == ERROR_FILE_NOT_FOUND) return S_OK;
    return HRESULT_FROM_WIN32(rc);
}
