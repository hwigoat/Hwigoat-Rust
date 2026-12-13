// Thin Windows SDK adapter. Never send an OS path to a renderer.
// Called on a fresh short-lived STA thread, not Chromium's UI or IO thread.
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <shobjidl.h>
#include <wrl/client.h>
#include <cwchar>

namespace {
using Microsoft::WRL::ComPtr;
int select_folder(HWND owner, wchar_t* buffer, size_t capacity) {
    ComPtr<IFileOpenDialog> dialog;
    if (FAILED(CoCreateInstance(__uuidof(FileOpenDialog), nullptr, CLSCTX_INPROC_SERVER,
                                IID_PPV_ARGS(dialog.GetAddressOf())))) return -1;
    FILEOPENDIALOGOPTIONS flags = 0;
    if (FAILED(dialog->GetOptions(&flags)) ||
        FAILED(dialog->SetOptions(flags | FOS_PICKFOLDERS | FOS_FORCEFILESYSTEM |
            FOS_PATHMUSTEXIST | FOS_NOCHANGEDIR | FOS_DONTADDTORECENT |
            FOS_NODEREFERENCELINKS | FOS_NOTESTFILECREATE))) return -1;
    dialog->SetTitle(L"탐색할 폴더 선택");
    DWORD pid = 0;
    if (!owner || !GetWindowThreadProcessId(owner, &pid) || pid != GetCurrentProcessId()) return -1;
    const HRESULT hr = dialog->Show(owner);
    if (hr == HRESULT_FROM_WIN32(ERROR_CANCELLED)) return 0;
    ComPtr<IShellItem> item;
    if (FAILED(hr) || FAILED(dialog->GetResult(item.GetAddressOf()))) return -1;
    PWSTR path = nullptr;
    if (FAILED(item->GetDisplayName(SIGDN_FILESYSPATH, &path)) || !path) return -1;
    const size_t n = wcslen(path);
    int result = -1;
    if (n >= 3 && n < capacity && path[1] == L':' && path[2] == L'\\') {
        const wchar_t drive[] = {path[0], L':', L'\\', 0};
        const UINT type = GetDriveTypeW(drive);
        if (type == DRIVE_FIXED || type == DRIVE_REMOVABLE || type == DRIVE_CDROM || type == DRIVE_RAMDISK) {
            wmemcpy(buffer, path, n);
            result = static_cast<int>(n);
        }
    }
    CoTaskMemFree(path);
    return result;
}
}

extern "C" int hwigoat_pick_folder(HWND owner, wchar_t* buffer, size_t capacity) {
    if (FAILED(CoInitializeEx(nullptr, COINIT_APARTMENTTHREADED | COINIT_DISABLE_OLE1DDE))) return -1;
    const int result = select_folder(owner, buffer, capacity);
    CoUninitialize();
    return result;
}
