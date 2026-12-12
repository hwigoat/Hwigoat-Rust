// Test-only WASAPI process-tree loopback. Emits numeric levels, never audio files.
#include <windows.h>
#include <mmdeviceapi.h>
#include <audioclient.h>
#include <audioclientactivationparams.h>
#include <wrl/implements.h>
#include <wrl/client.h>
#include <algorithm>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>

using Microsoft::WRL::ComPtr;
using Microsoft::WRL::FtmBase;
using Microsoft::WRL::RuntimeClass;
using Microsoft::WRL::RuntimeClassFlags;
using Microsoft::WRL::ClassicCom;
using Microsoft::WRL::Make;

class Activation final
    : public RuntimeClass<RuntimeClassFlags<ClassicCom>, FtmBase, IActivateAudioInterfaceCompletionHandler> {
public:
    HANDLE done = CreateEventW(nullptr, TRUE, FALSE, nullptr);
    HRESULT result = E_PENDING;
    ComPtr<IAudioClient> client;
    ~Activation() { if (done) CloseHandle(done); }
    STDMETHODIMP ActivateCompleted(IActivateAudioInterfaceAsyncOperation* operation) override {
        HRESULT activation = E_FAIL;
        ComPtr<IUnknown> audio;
        result = operation->GetActivateResult(&activation, audio.GetAddressOf());
        if (SUCCEEDED(result)) result = activation;
        if (SUCCEEDED(result)) result = audio.As(&client);
        SetEvent(done);
        return S_OK;
    }
};

static void checked(HRESULT result, const char* action) {
    if (FAILED(result)) {
        std::fprintf(stderr, "%s failed: 0x%08lx\n", action, static_cast<unsigned long>(result));
        std::exit(3);
    }
}

// Known render signal using WASAPI directly, independent of winsound and CEF.
static int render_control() {
    ComPtr<IMMDeviceEnumerator> enumerator;
    checked(CoCreateInstance(__uuidof(MMDeviceEnumerator), nullptr, CLSCTX_INPROC_SERVER,
                            IID_PPV_ARGS(enumerator.GetAddressOf())), "endpoint enumeration");
    ComPtr<IMMDevice> endpoint;
    checked(enumerator->GetDefaultAudioEndpoint(eRender, eConsole, endpoint.GetAddressOf()),
            "default render endpoint");
    DWORD state = 0;
    checked(endpoint->GetState(&state), "render endpoint state");
    if (state != DEVICE_STATE_ACTIVE) return 3;
    ComPtr<IAudioClient> client;
    checked(endpoint->Activate(__uuidof(IAudioClient), CLSCTX_INPROC_SERVER, nullptr,
                              reinterpret_cast<void**>(client.GetAddressOf())), "render activate");
    WAVEFORMATEX format{WAVE_FORMAT_PCM, 2, 44100, 176400, 4, 16, 0};
    checked(client->Initialize(AUDCLNT_SHAREMODE_SHARED, AUDCLNT_STREAMFLAGS_AUTOCONVERTPCM |
        AUDCLNT_STREAMFLAGS_SRC_DEFAULT_QUALITY, 1000000, 0, &format, nullptr), "render initialize");
    ComPtr<IAudioRenderClient> render;
    checked(client->GetService(IID_PPV_ARGS(render.GetAddressOf())), "render service");
    UINT32 capacity = 0;
    checked(client->GetBufferSize(&capacity), "render buffer size");
    unsigned index = 0;
    auto fill = [&](UINT32 count) {
        if (!count) return;
        BYTE* data = nullptr;
        checked(render->GetBuffer(count, &data), "render buffer");
        auto* out = reinterpret_cast<short*>(data);
        for (UINT32 i = 0; i < count; ++i) {
            const auto v = static_cast<short>(12000 * std::sin(6.283185307179586 * 440 * index++ / 44100));
            out[2*i] = out[2*i+1] = v;
            if (index == 44100) index = 0;
        }
        checked(render->ReleaseBuffer(count, 0), "release render buffer");
    };
    fill(capacity);
    checked(client->Start(), "start render control");
    std::puts("READY_RENDER");
    std::fflush(stdout);
    const auto deadline = GetTickCount64() + 5500;
    while (GetTickCount64() < deadline) {
        UINT32 padding = 0;
        checked(client->GetCurrentPadding(&padding), "render padding");
        if (padding > capacity) return 3;
        fill(capacity - padding);
        Sleep(8);
    }
    checked(client->Stop(), "stop render control");
    return 0;
}

int main(int argc, char** argv) {
    if (argc != 2) return 2;
    if (std::strcmp(argv[1], "--render-control") == 0) {
        checked(CoInitializeEx(nullptr, COINIT_MULTITHREADED), "COM init render");
        const int result = render_control();
        CoUninitialize();
        return result;
    }
    char* end = nullptr;
    const auto pid = std::strtoul(argv[1], &end, 10);
    if (!pid || !end || *end || argv[1][0] == '-') return 2;
    checked(CoInitializeEx(nullptr, COINIT_MULTITHREADED), "COM init");
    auto callback = Make<Activation>();
    if (!callback || !callback->done) return 3;
    AUDIOCLIENT_ACTIVATION_PARAMS params{};
    params.ActivationType = AUDIOCLIENT_ACTIVATION_TYPE_PROCESS_LOOPBACK;
    params.ProcessLoopbackParams.TargetProcessId = pid;
    params.ProcessLoopbackParams.ProcessLoopbackMode = PROCESS_LOOPBACK_MODE_INCLUDE_TARGET_PROCESS_TREE;
    PROPVARIANT variant{};
    variant.vt = VT_BLOB;
    variant.blob.cbSize = sizeof(params);
    variant.blob.pBlobData = reinterpret_cast<BYTE*>(&params);
    ComPtr<IActivateAudioInterfaceAsyncOperation> op;
    checked(ActivateAudioInterfaceAsync(VIRTUAL_AUDIO_DEVICE_PROCESS_LOOPBACK, __uuidof(IAudioClient),
                                      &variant, callback.Get(), op.GetAddressOf()), "loopback activate");
    if (WaitForSingleObject(callback->done, 5000) != WAIT_OBJECT_0) {
        std::fputs("loopback activation timed out\n", stderr);
        return 3;
    }
    checked(callback->result, "loopback activation result");
    auto& client = callback->client;
    WAVEFORMATEX format{WAVE_FORMAT_PCM, 2, 44100, 176400, 4, 16, 0};
    checked(client->Initialize(AUDCLNT_SHAREMODE_SHARED, AUDCLNT_STREAMFLAGS_LOOPBACK |
        AUDCLNT_STREAMFLAGS_AUTOCONVERTPCM | AUDCLNT_STREAMFLAGS_EVENTCALLBACK, 0, 0, &format, nullptr),
        "initialize capture");
    const HANDLE ready = CreateEventW(nullptr, FALSE, FALSE, nullptr);
    if (!ready) return 3;
    checked(client->SetEventHandle(ready), "capture event");
    ComPtr<IAudioCaptureClient> capture;
    checked(client->GetService(IID_PPV_ARGS(capture.GetAddressOf())), "capture service");
    checked(client->Start(), "start capture");
    unsigned long long frames = 0, active = 0;
    int peak = 0;
    double sum = 0;
    const auto deadline = GetTickCount64() + 1400;
    while (GetTickCount64() < deadline) {
        WaitForSingleObject(ready, 50);
        UINT32 n = 0;
        checked(capture->GetNextPacketSize(&n), "packet size");
        while (n && GetTickCount64() < deadline) {
            DWORD flags = 0;
            BYTE* raw = nullptr;
            checked(capture->GetBuffer(&raw, &n, &flags, nullptr, nullptr), "get capture buffer");
            if (raw && !(flags & AUDCLNT_BUFFERFLAGS_SILENT)) {
                const auto* samples = reinterpret_cast<const short*>(raw);
                for (UINT32 i = 0; i < n; ++i) {
                    const int amplitude = std::max(std::abs(int(samples[2*i])), std::abs(int(samples[2*i+1])));
                    peak = std::max(peak, amplitude);
                    active += amplitude >= 200;
                    sum += double(amplitude) * amplitude;
                }
            }
            frames += n;
            checked(capture->ReleaseBuffer(n), "release capture buffer");
            checked(capture->GetNextPacketSize(&n), "next packet");
        }
    }
    checked(client->Stop(), "stop capture");
    CloseHandle(ready);
    std::printf("{\"frames\":%llu,\"active\":%llu,\"peak\":%d,\"rms\":%.3f}\n",
                frames, active, peak, frames ? std::sqrt(sum / frames) : 0.0);
    capture.Reset();
    op.Reset();
    callback.Reset();
    CoUninitialize();
    return 0;
}
