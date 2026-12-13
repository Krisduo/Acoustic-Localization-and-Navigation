# NEW: standalone synthetic runtime/replay harness; not part of the production target.
QT += core gui network widgets testlib
CONFIG += console c++17
CONFIG -= app_bundle
TARGET = p03_logger_runtime_test

SOURCES += \
    GatewayBridge.cpp \
    WaveStreamProtocol.cpp \
    p03_logger_runtime_test.cpp \
    MainWindow.cpp \
    MapView.cpp \
    BsConfigDialog.cpp

# MODIFIED: compile the same E2 channel and logger used by the production entry.
HEADERS += \
    E2Control.h \
    ExperimentLog.h \
    GatewayBridge.h \
    Protocol.h \
    WaveStreamProtocol.h \
    MainWindow.h \
    MapView.h \
    BsConfigDialog.h \
    ../../StandardEventLog.h \
    ../../StandardEventsRuntimeTests.h
