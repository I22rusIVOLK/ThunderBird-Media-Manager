#include <windows.h>
#include <wchar.h>
int WINAPI wWinMain(HINSTANCE h,HINSTANCE old,LPWSTR arg,int show){
    WCHAR root[4096],exe[4200],cmd[9000];
    DWORD n=GetModuleFileNameW(NULL,root,4096);
    if(!n || n>=4096) return 1;
    *wcsrchr(root,L'\\')=0;
    swprintf(exe,4200,L"%ls\\runtime\\pythonw.exe",root);
    swprintf(cmd,9000,L"\"%ls\" \"%ls\\app.py\"",exe,root);
    STARTUPINFOW si={0}; si.cb=sizeof(si);
    PROCESS_INFORMATION pi={0};
    if(!CreateProcessW(exe,cmd,NULL,NULL,FALSE,0,NULL,root,&si,&pi)){
        MessageBoxW(NULL,L"Extract the complete ZIP first. Run Diagnose.cmd for details.",L"ThunderBird",MB_ICONERROR);
        return 1;
    }
    CloseHandle(pi.hThread);
    WaitForSingleObject(pi.hProcess,INFINITE);
    DWORD code=0;
    GetExitCodeProcess(pi.hProcess,&code);
    CloseHandle(pi.hProcess);
    if(code)MessageBoxW(NULL,L"Please run Diagnose.cmd in the same folder.",L"ThunderBird",MB_ICONERROR);
    return code;
}
