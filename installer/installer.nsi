; 晋江市虹启智信息咨询工作室
; 飞扬研发中心
; 负责人 吴赐虹
;
; AI 远程运维助手 · 被控端 安装程序（NSIS Unicode）
; 安装后自动运行、显示配对码、其余交给控制端。

Unicode true

!define APP_NAME        "AI远程运维助手-被控端"
!define APP_VERSION     "1.0.0"
!define APP_EXE         "WorkingOpsAgent.exe"
!define APP_PUBLISHER   "晋江市虹启智信息咨询工作室"
!define RUN_KEY         "Software\Microsoft\Windows\CurrentVersion\Run"
!define APP_KEY         "Software\Microsoft\Windows\CurrentVersion\Uninstall\WorkingOpsAgent"
!define COMPANY_KEY     "Software\WorkingOps\WorkingOpsAgent"

Name          "${APP_NAME} v${APP_VERSION}"
OutFile       "C:/Users/Administrator/WorkBuddy/2026-12-11-12-47-25/remote-ops-ai/installer/dist/WorkingOpsAgent_Setup_v${APP_VERSION}.exe"
InstallDir    "$PROGRAMFILES64\WorkingOpsAgent"
InstallDirRegKey HKLM "${COMPANY_KEY}" "InstallDir"
RequestExecutionLevel admin
SetCompressor /SOLID lzma
ShowInstDetails show
ShowUnInstDetails show

; ---------- 现代界面 ----------
!include "MUI2.nsh"
!define MUI_ABORTWARNING
!define MUI_ICON "${NSISDIR}\Contrib\Graphics\Icons\modern-install.ico"
!define MUI_UNICON "${NSISDIR}\Contrib\Graphics\Icons\modern-uninstall.ico"

!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_LICENSE "LICENSE.txt"
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_INSTFILES
!define MUI_FINISHPAGE_TITLE "安装完成"
!define MUI_FINISHPAGE_TEXT "被控端已安装。程序将自动启动并在屏幕显示配对码，把配对码告诉运维人员即可。"
!insertmacro MUI_PAGE_FINISH

!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "SimpChinese"

; ---------- 安装段 ----------
Section "安装被控端" SecMain
  ; 强制 64 位注册表视图：确保开机自启项写入有效的 Run 键
  SetRegView 64
  SetOutPath "$INSTDIR"
  DetailPrint "安装主程序..."
  File "${APP_EXE}"

  ; 写入卸载程序
  WriteUninstaller "$INSTDIR\uninstall.exe"

  ; 桌面快捷方式
  CreateShortcut "$DESKTOP\${APP_NAME}.lnk" "$INSTDIR\${APP_EXE}" "" "$INSTDIR\${APP_EXE}" 0

  ; 开始菜单快捷方式
  CreateDirectory "$SMPROGRAMS\${APP_NAME}"
  CreateShortcut "$SMPROGRAMS\${APP_NAME}\${APP_NAME}.lnk" "$INSTDIR\${APP_EXE}" "" "$INSTDIR\${APP_EXE}" 0
  CreateShortcut "$SMPROGRAMS\${APP_NAME}\卸载.lnk" "$INSTDIR\uninstall.exe"

  ; 注册表：安装信息 + 开机自启（授权式运维需常驻，可在任务管理器禁用）
  WriteRegStr HKLM "${APP_KEY}" "DisplayName" "${APP_NAME} ${APP_VERSION}"
  WriteRegStr HKLM "${APP_KEY}" "DisplayVersion" "${APP_VERSION}"
  WriteRegStr HKLM "${APP_KEY}" "Publisher" "${APP_PUBLISHER}"
  WriteRegStr HKLM "${APP_KEY}" "InstallDir" "$INSTDIR"
  WriteRegStr HKLM "${APP_KEY}" "UninstallString" '"$INSTDIR\uninstall.exe"'
  WriteRegDWORD HKLM "${APP_KEY}" "NoModify" 1
  WriteRegDWORD HKLM "${APP_KEY}" "NoRepair" 1
  WriteRegStr HKLM "${COMPANY_KEY}" "InstallDir" "$INSTDIR"
  WriteRegStr HKLM "${RUN_KEY}" "WorkingOpsAgent" '"$INSTDIR\${APP_EXE}"'

  ; 安装完成立即启动
  DetailPrint "启动被控端..."
  Exec '"$INSTDIR\${APP_EXE}"'
SectionEnd

; ---------- 卸载段 ----------
Section "Uninstall"
  SetRegView 64
  DetailPrint "停止被控端服务..."
  nsExec::ExecToLog 'taskkill /F /IM ${APP_EXE}'
  Sleep 1

  Delete "$INSTDIR\${APP_EXE}"
  Delete "$INSTDIR\uninstall.exe"
  RMDir "$INSTDIR"

  Delete "$DESKTOP\${APP_NAME}.lnk"
  Delete "$SMPROGRAMS\${APP_NAME}\${APP_NAME}.lnk"
  Delete "$SMPROGRAMS\${APP_NAME}\卸载.lnk"
  RMDir "$SMPROGRAMS\${APP_NAME}"

  DeleteRegValue HKLM "${RUN_KEY}" "WorkingOpsAgent"
  DeleteRegKey HKLM "${APP_KEY}"
  DeleteRegKey HKLM "${COMPANY_KEY}"
SectionEnd
