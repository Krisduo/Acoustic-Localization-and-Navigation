/*
 * main_ui.cpp - Qt 上位机入口
 */

#include "MainWindow.h"
#include <QApplication>
#include <QFont>
#include "ExperimentLog.h" // NEW

int main(int argc, char* argv[])
{
    QApplication app(argc, argv);
    app.setApplicationName("LoRa Gateway Monitor");
    app.setOrganizationName("GatewayUI");

    QFont font("Segoe UI");
    font.setPointSize(10);
    app.setFont(font);

    MainWindow w;
    ExperimentLog experiment(app, w.experimentBridge(), w.e2Control()); // MODIFIED
    w.show();
    return app.exec();
}
