# Qt Widgets GUI.
#
# 화면 코드는 라이브러리로 두고 실행 파일은 main.cpp 만 갖는다 — 테스트가
# 화면 위젯을 직접 두드려 볼 수 있어야 하기 때문이다.
#
# Qt 는 LGPLv3 로 사용하므로 반드시 동적 링크한다(정적 링크 금지).
# 자세한 내용은 README 의 라이선스 절을 참고.

find_package(Qt6 REQUIRED COMPONENTS Widgets Multimedia)

qt_standard_project_setup()

qt_add_library(splash_ui_lib STATIC
  main_window.cpp
  main_window.h
  map_view.cpp
  map_view.h
  tile_palette.cpp
  tile_palette.h
  unit_palette.cpp
  unit_palette.h
  mini_map.cpp
  mini_map.h
  eud_calculator.cpp
  eud_calculator.h
  eud_build_dialog.cpp
  eud_build_dialog.h
  object_tree.cpp
  object_tree.h
  brush_palette.cpp
  brush_palette.h
  code_editor.cpp
  code_editor_pane.cpp
  code_editor_pane.h
  code_editor.h
  briefing_editor.cpp
  briefing_editor.h
  location_editor.cpp
  location_editor.h
  log_panel.cpp
  log_panel.h
  preset_editor.cpp
  preset_editor.h
  settings_dialogs.cpp
  sound_editor.cpp
  sound_editor.h
  string_editor.cpp
  switch_editor.cpp
  switch_editor.h
  string_editor.h
  settings_dialogs.h
  trigger_argument_panel.cpp
  trigger_argument_panel.h
  trigger_editor.cpp
  trigger_editor.h
  sound_player.cpp
  sound_player.h
)

target_link_libraries(splash_ui_lib PUBLIC splash_core Qt6::Widgets Qt6::Multimedia)

target_include_directories(splash_ui_lib PUBLIC "${CMAKE_SOURCE_DIR}/src")

target_compile_definitions(splash_ui_lib PUBLIC
  SPLASH_VERSION="${PROJECT_VERSION}"
)

if(NOT MSVC)
  target_compile_options(splash_ui_lib PRIVATE -Wall -Wextra)
endif()

qt_add_executable(splash-editor
  main.cpp
)

target_link_libraries(splash-editor PRIVATE splash_ui_lib)

set_target_properties(splash-editor PROPERTIES
  WIN32_EXECUTABLE TRUE
)

if(APPLE)
  # macOS 상단바·Dock 이름은 실행 파일이 아니라 번들의 CFBundleName 이다.
  set_target_properties(splash-editor PROPERTIES
    MACOSX_BUNDLE TRUE
    MACOSX_BUNDLE_BUNDLE_NAME "Splash Editor"
    MACOSX_BUNDLE_GUI_IDENTIFIER "dev.splasheditor.SplashEditor"
    MACOSX_BUNDLE_BUNDLE_VERSION "${PROJECT_VERSION}"
    MACOSX_BUNDLE_SHORT_VERSION_STRING "${PROJECT_VERSION}"
    MACOSX_BUNDLE_INFO_STRING "StarCraft: Brood War / Remastered map editor"
    MACOSX_BUNDLE_COPYRIGHT "MIT License"
    MACOSX_BUNDLE_INFO_PLIST "${CMAKE_CURRENT_SOURCE_DIR}/Info.plist.in"
  )

  # README 의 ./build/src/ui/splash-editor 경로가 그대로 먹히게 한다.
  # 심볼릭 링크로 띄우면 번들 Info.plist 를 못 찾아 상단바가 splash-editor 로
  # 남으므로, .app 안 실행 파일을 절대 경로로 띄우는 래퍼를 둔다.
  file(WRITE "${CMAKE_CURRENT_BINARY_DIR}/splash-editor.wrapper"
"#!/bin/sh
dir=\$(cd \"\$(dirname \"\$0\")\" && pwd)
exec \"\$dir/splash-editor.app/Contents/MacOS/splash-editor\" \"\$@\"
")
  add_custom_command(TARGET splash-editor POST_BUILD
    COMMAND "${CMAKE_COMMAND}" -E rm -f
      "$<TARGET_BUNDLE_DIR:splash-editor>/../splash-editor"
    COMMAND "${CMAKE_COMMAND}" -E copy
      "${CMAKE_CURRENT_BINARY_DIR}/splash-editor.wrapper"
      "$<TARGET_BUNDLE_DIR:splash-editor>/../splash-editor"
    COMMAND /bin/chmod +x
      "$<TARGET_BUNDLE_DIR:splash-editor>/../splash-editor"
    COMMENT "개발용 splash-editor 래퍼를 번들 실행 파일에 맞춥니다"
  )
endif()

if(NOT MSVC)
  target_compile_options(splash-editor PRIVATE -Wall -Wextra)
endif()

# Qt 를 동적 링크로 쓰고 있는지 확인한다. LGPLv3 준수의 핵심 조건이므로
# 실수로 정적 Qt 에 링크되면 빌드 시점에 알아야 한다.
get_target_property(_qt_core_type Qt6::Core TYPE)
if(_qt_core_type STREQUAL "STATIC_LIBRARY")
  message(FATAL_ERROR
    "정적 Qt 가 감지되었습니다. Splash Editor 는 Qt 를 LGPLv3 하에 동적 링크로만 사용합니다.\n"
    "공유 라이브러리 Qt 빌드를 사용하세요.")
endif()
