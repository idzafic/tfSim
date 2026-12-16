set(TFSIMGUI_NAME tfSimGUI)

file(GLOB TFSIMGUI_SOURCES ${CMAKE_CURRENT_LIST_DIR}/src/*.cpp ${CMAKE_CURRENT_LIST_DIR}/src/*/*.cpp)
file(GLOB TFSIMGUI_INCS ${CMAKE_CURRENT_LIST_DIR}/src/*.h)
file(GLOB TFSIMGUI_INC_MODEL ${CMAKE_CURRENT_LIST_DIR}/src/model/*.h)
file(GLOB TFSIMGUI_INC_VIEW ${CMAKE_CURRENT_LIST_DIR}/src/view/*.h)
file(GLOB TFSIMGUI_INC_PROPERTY ${CMAKE_CURRENT_LIST_DIR}/src/property/*.h)
file(GLOB TFSIMGUI_INC_PLOT ${CMAKE_CURRENT_LIST_DIR}/src/plot/*.h)
file(GLOB TFSIMGUI_INC_SOLVE ${CMAKE_CURRENT_LIST_DIR}/src/solve/*.h)
file(GLOB TFSIMGUI_INC_TD ${NATID_SDK_INC}/td/*.h)
file(GLOB TFSIMGUI_INC_GUI ${NATID_SDK_INC}/gui/*.h)
file(GLOB TFSIMGUI_INC_GUI_PLOT ${NATID_SDK_INC}/gui/plot/*.h)

#Application icon
set(TFSIMGUI_PLIST ${CMAKE_CURRENT_LIST_DIR}/res/appIcon/AppIcon.plist)
#AppIcon.plist uses Xcode placeholders, $(EXECUTABLE_NAME) and so on. Only the Xcode generator expands them;
#with Makefiles or Ninja the bundle would name a missing executable and could not be started from Finder or
#with `open`. For those generators write a copy with the values filled in.
if(APPLE AND NOT CMAKE_GENERATOR STREQUAL "Xcode")
	file(READ ${TFSIMGUI_PLIST} _tfsimPlist)
	string(REPLACE "$(EXECUTABLE_NAME)" "${TFSIMGUI_NAME}" _tfsimPlist "${_tfsimPlist}")
	string(REPLACE "$(PRODUCT_NAME)" "${TFSIMGUI_NAME}" _tfsimPlist "${_tfsimPlist}")
	string(REPLACE "$(PRODUCT_BUNDLE_IDENTIFIER)" "ba.etf.tfSimGUI" _tfsimPlist "${_tfsimPlist}")
	string(REPLACE "$(PRODUCT_BUNDLE_PACKAGE_TYPE)" "APPL" _tfsimPlist "${_tfsimPlist}")
	string(REPLACE "$(DEVELOPMENT_LANGUAGE)" "en" _tfsimPlist "${_tfsimPlist}")
	string(REPLACE "$(MACOSX_DEPLOYMENT_TARGET)" "${CMAKE_OSX_DEPLOYMENT_TARGET}" _tfsimPlist "${_tfsimPlist}")
	file(WRITE ${CMAKE_CURRENT_BINARY_DIR}/generated/Info.plist "${_tfsimPlist}")
	set(TFSIMGUI_PLIST ${CMAKE_CURRENT_BINARY_DIR}/generated/Info.plist)
endif()
if(WIN32)
	set(TFSIMGUI_WINAPP_ICON ${CMAKE_CURRENT_LIST_DIR}/res/appIcon/winAppIcon.rc)
else()
	set(TFSIMGUI_WINAPP_ICON ${CMAKE_CURRENT_LIST_DIR}/res/appIcon/winAppIcon.cpp)
endif()

add_executable(${TFSIMGUI_NAME} ${TFSIMGUI_INCS} ${TFSIMGUI_INC_MODEL} ${TFSIMGUI_INC_VIEW} ${TFSIMGUI_INC_PROPERTY}
		${TFSIMGUI_INC_PLOT} ${TFSIMGUI_INC_SOLVE} ${TFSIMGUI_SOURCES}
		${TFSIMGUI_INC_TD} ${TFSIMGUI_INC_GUI} ${TFSIMGUI_INC_GUI_PLOT} ${TFSIMGUI_WINAPP_ICON})

source_group("inc"            FILES ${TFSIMGUI_INCS})
source_group("inc\\model"     FILES ${TFSIMGUI_INC_MODEL})
source_group("inc\\view"      FILES ${TFSIMGUI_INC_VIEW})
source_group("inc\\property"  FILES ${TFSIMGUI_INC_PROPERTY})
source_group("inc\\plot"      FILES ${TFSIMGUI_INC_PLOT})
source_group("inc\\solve"     FILES ${TFSIMGUI_INC_SOLVE})
source_group("inc\\td"        FILES ${TFSIMGUI_INC_TD})
source_group("inc\\gui"       FILES ${TFSIMGUI_INC_GUI})
source_group("inc\\gui\\plot" FILES ${TFSIMGUI_INC_GUI_PLOT})
source_group("src"            FILES ${TFSIMGUI_SOURCES})

#default network of "New simulation", embedded as a string (regenerated at build time when the template changes)
set(TFSIM_TPL_DIR ${CMAKE_CURRENT_LIST_DIR}/res/templates)
set(TFSIM_GEN_HDR ${CMAKE_CURRENT_BINARY_DIR}/generated/DefaultNetwork.h)
add_custom_command(OUTPUT ${TFSIM_GEN_HDR}
	COMMAND ${CMAKE_COMMAND} -DIN=${TFSIM_TPL_DIR}/new_network.xml -DHIN=${TFSIM_TPL_DIR}/DefaultNetwork.h.in -DOUT=${TFSIM_GEN_HDR} -P ${TFSIM_TPL_DIR}/embed.cmake
	DEPENDS ${TFSIM_TPL_DIR}/new_network.xml ${TFSIM_TPL_DIR}/DefaultNetwork.h.in ${TFSIM_TPL_DIR}/embed.cmake
	COMMENT "Embedding the default network")
target_sources(${TFSIMGUI_NAME} PRIVATE ${TFSIM_GEN_HDR})
target_include_directories(${TFSIMGUI_NAME} PRIVATE ${CMAKE_CURRENT_BINARY_DIR}/generated)

#default location of the tfsim Python package (can be changed in the General settings)
target_compile_definitions(${TFSIMGUI_NAME} PRIVATE TFSIM_SRC_DIR="${CMAKE_CURRENT_LIST_DIR}/../src")
#symbol XML files, read for the connection points of the symbols (view/SymbolPins.h)
target_compile_definitions(${TFSIMGUI_NAME} PRIVATE TFSIM_RES_DIR="${CMAKE_CURRENT_LIST_DIR}/res" TFSIM_SDK_DIR="${NATID_SDK_ROOT}")

target_link_libraries(${TFSIMGUI_NAME} debug ${MU_LIB_DEBUG} debug ${NATGUI_LIB_DEBUG} debug ${NATPLOT_LIB_DEBUG}
		optimized ${MU_LIB_RELEASE} optimized ${NATGUI_LIB_RELEASE} optimized ${NATPLOT_LIB_RELEASE})

setTargetPropertiesForGUIApp(${TFSIMGUI_NAME} ${TFSIMGUI_PLIST})

#the SDK libraries are found without DYLD_LIBRARY_PATH (start from Finder, open, or a shell)
if(APPLE)
	set_target_properties(${TFSIMGUI_NAME} PROPERTIES BUILD_RPATH "${NATID_SDK_ROOT}/bin/lib")
endif()

setAppIcon(${TFSIMGUI_NAME} ${CMAKE_CURRENT_LIST_DIR})

setIDEPropertiesForGUIExecutable(${TFSIMGUI_NAME} ${CMAKE_CURRENT_LIST_DIR})

setPlatformDLLPath(${TFSIMGUI_NAME})
