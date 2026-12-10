#pragma once
#include <cstdint>

// CLSID of Kranthi Cam Media Foundation Source COM object
// {E5B4A821-7C93-4F2D-9A14-8B3D2C1E4F01}
static constexpr wchar_t KCAM_SOURCE_CLSID_STR[] = L"{E5B4A821-7C93-4F2D-9A14-8B3D2C1E4F01}";
static constexpr wchar_t KCAM_FRIENDLY_NAME[]    = L"Kranthi Cam";

// File-backed shared memory path readable by Session 0 (LOCAL SERVICE FrameServer)
// and writable by Session 1 (non-admin KranthiCam.exe).
static constexpr wchar_t KCAM_SHM_FILE_PATH[] = L"C:\\ProgramData\\KranthiCam\\kranthi_frame.shm";

static constexpr uint32_t KCAM_SHM_MAGIC   = 0x4B43414Du; // "KCAM"
static constexpr uint32_t KCAM_SHM_VERSION = 2u;
static constexpr uint32_t KCAM_FMT_NV12    = 1u;

static constexpr uint32_t KCAM_MAX_W = 1920u;
static constexpr uint32_t KCAM_MAX_H = 1080u;
static constexpr uint32_t KCAM_MAX_NV12_BYTES = (KCAM_MAX_W * KCAM_MAX_H * 3u) / 2u;

#pragma pack(push, 1)
struct KranthiShmHeader {
    uint32_t magic;
    uint32_t version;
    uint32_t width;
    uint32_t height;
    uint32_t format;       // 1 = NV12
    uint32_t frame_seq;    // Seqlock: odd while writer updates, even when complete
    uint64_t timestamp_us; // Epoch microseconds when frame was written
};
#pragma pack(pop)

static_assert(sizeof(KranthiShmHeader) == 32, "KranthiShmHeader must be exactly 32 bytes");
static constexpr size_t KCAM_SHM_TOTAL_BYTES = sizeof(KranthiShmHeader) + KCAM_MAX_NV12_BYTES;
