/* Starts the overlay with the Python kept in the "runtime" folder beside this exe. Built by build_exe.py. */
#define WIN32_LEAN_AND_MEAN
#include <Python.h>
#include <windows.h>

static wchar_t home[MAX_PATH * 2];

static int fail(const wchar_t *text) {
    MessageBoxW(NULL, text, L"Path of Ba'al", MB_ICONERROR | MB_SETFOREGROUND);
    return 1;
}

static void inside(wchar_t *out, const wchar_t *name) {
    _snwprintf(out, MAX_PATH * 2 - 1, L"%ls\\%ls", home, name);
    out[MAX_PATH * 2 - 1] = 0;
}

int WINAPI wWinMain(HINSTANCE instance, HINSTANCE before, PWSTR line, int show) {
    wchar_t runtime[MAX_PATH * 2], path[MAX_PATH * 2], script[MAX_PATH * 2];
    DWORD size = GetModuleFileNameW(NULL, home, MAX_PATH);
    wchar_t *slash = size && size < MAX_PATH ? wcsrchr(home, L'\\') : NULL;
    if (!slash) return fail(L"This folder's path is too long. Move the overlay somewhere shorter.");
    *slash = 0;
    SetCurrentDirectoryW(home);
    inside(runtime, L"runtime");
    inside(script, L"main.py");
    inside(path, PY_DLL);
    if (GetFileAttributesW(script) == INVALID_FILE_ATTRIBUTES || GetFileAttributesW(path) == INVALID_FILE_ATTRIBUTES)
        return fail(L"Some files are missing. Keep this exe in its folder, next to main.py, app and runtime.\n\n"
                    L"To start it from elsewhere, make a shortcut to it.");
    SetDllDirectoryW(runtime); /* the Python functions below are delay-bound through this folder */
    HMODULE python = LoadLibraryExW(path, NULL, LOAD_WITH_ALTERED_SEARCH_PATH);
    if (!python) return fail(L"The runtime folder could not be loaded.");

#define FN(name) __typeof__(&name) p_##name = (__typeof__(&name))(void *)GetProcAddress(python, #name); \
    if (!p_##name) return fail(L"The runtime folder is damaged.")
    FN(PyConfig_InitIsolatedConfig);
    FN(PyConfig_SetString);
    FN(PyConfig_SetArgv);
    FN(PyWideStringList_Append);
    FN(Py_InitializeFromConfig);
    FN(PyStatus_Exception);
    FN(PyConfig_Clear);
    FN(Py_RunMain);

    inside(path, L"runtime\\tcl8.6");
    _wputenv_s(L"TCL_LIBRARY", path);
    inside(path, L"runtime\\tk8.6");
    _wputenv_s(L"TK_LIBRARY", path);

    PyConfig config;
    p_PyConfig_InitIsolatedConfig(&config);
    config.write_bytecode = 0;
    config.module_search_paths_set = 1;
    PyStatus status = p_PyConfig_SetString(&config, &config.home, runtime);
    if (!p_PyStatus_Exception(status)) status = p_PyConfig_SetString(&config, &config.run_filename, script);
    if (!p_PyStatus_Exception(status)) status = p_PyConfig_SetArgv(&config, __argc, __wargv);
    inside(path, PY_ZIP);
    if (!p_PyStatus_Exception(status)) status = p_PyWideStringList_Append(&config.module_search_paths, path);
    if (!p_PyStatus_Exception(status)) status = p_PyWideStringList_Append(&config.module_search_paths, runtime);
    if (!p_PyStatus_Exception(status)) status = p_PyWideStringList_Append(&config.module_search_paths, home);
    config.parse_argv = 0;
    if (!p_PyStatus_Exception(status)) status = p_Py_InitializeFromConfig(&config);
    p_PyConfig_Clear(&config);
    if (p_PyStatus_Exception(status)) return fail(L"Python could not start from the runtime folder.");
    return p_Py_RunMain();
}
