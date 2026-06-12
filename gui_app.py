import sys
import os
import sqlite3
from pathlib import Path
import psutil
import datetime

from PyQt6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QGridLayout, QPushButton, QFileDialog, QCheckBox, QProgressBar,
    QLabel, QLineEdit, QGroupBox, QMessageBox
)
from PyQt6.QtCore import QProcess, Qt


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Панель управления Парсингом Прайсов")
        self.setMinimumSize(600, 350)

        self.process = None
        self.is_paused = False

        self.total_articles = 0
        self.processed_articles = 0
        self.selected_sites_count = 0

        self.init_ui()

    def init_ui(self):
        central_widget = QWidget()
        self.setCentralWidget(central_widget)
        main_layout = QVBoxLayout(central_widget)

        # 1. Выбор файла
        file_group = QGroupBox("Исходные данные")
        file_layout = QHBoxLayout()
        self.txt_file_path = QLineEdit("Product_price_list.xlsx")
        btn_browse = QPushButton("Обзор...")
        btn_browse.clicked.connect(self.browse_file)
        file_layout.addWidget(self.txt_file_path)
        file_layout.addWidget(btn_browse)
        file_group.setLayout(file_layout)
        main_layout.addWidget(file_group)

        # 2. Выбор сайтов
        sites_group = QGroupBox("Сайты поставщиков для обработки")
        sites_layout = QGridLayout()
        self.chk_dct = QCheckBox("dct-parts.ru (Scrapy)", checked=True)
        self.chk_mixtcar = QCheckBox("mixtcar.ru (Scrapy)", checked=True)
        self.chk_wilmart = QCheckBox("wilmart-sale.com (Scrapy)", checked=True)
        self.chk_gkun = QCheckBox("gkunservice.ru (Scrapy)", checked=True)
        self.chk_forkshop = QCheckBox("forkshop.ru (Playwright)", checked=True)

        sites_layout.addWidget(self.chk_dct, 0, 0)
        sites_layout.addWidget(self.chk_mixtcar, 0, 1)
        sites_layout.addWidget(self.chk_wilmart, 1, 0)
        sites_layout.addWidget(self.chk_gkun, 1, 1)
        sites_layout.addWidget(self.chk_forkshop, 2, 0, 1, 2)
        sites_group.setLayout(sites_layout)
        main_layout.addWidget(sites_group)

        # 3. Индикаторы прогресса
        progress_group = QGroupBox("Прогресс выполнения")
        progress_layout = QVBoxLayout()
        self.lbl_counter = QLabel("Отработано задач: 0 / 0")
        self.progress_bar = QProgressBar()
        self.progress_bar.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_status = QLabel("Статус: Ожидание запуска")

        progress_layout.addWidget(self.lbl_counter)
        progress_layout.addWidget(self.progress_bar)
        progress_layout.addWidget(self.lbl_status)
        progress_group.setLayout(progress_layout)
        main_layout.addWidget(progress_group)

        # 4. Кнопки управления
        btn_layout = QHBoxLayout()
        self.btn_start = QPushButton("🚀 Старт")
        self.btn_pause = QPushButton("⏸️ Пауза")
        self.btn_cancel = QPushButton("🛑 Отмена")
        self.btn_clear_cache = QPushButton("🧹 Очистить кэш")

        self.btn_pause.setEnabled(False)
        self.btn_cancel.setEnabled(False)

        self.btn_start.clicked.connect(self.start_scraping)
        self.btn_pause.clicked.connect(self.toggle_pause)
        self.btn_cancel.clicked.connect(self.cancel_scraping)
        self.btn_clear_cache.clicked.connect(self.clear_cache_db)

        btn_layout.addWidget(self.btn_start)
        btn_layout.addWidget(self.btn_pause)
        btn_layout.addWidget(self.btn_cancel)
        btn_layout.addWidget(self.btn_clear_cache)
        main_layout.addLayout(btn_layout)

    def browse_file(self):
        file_name, _ = QFileDialog.getOpenFileName(self, "Выберите файл артикулов", "", "Excel Files (*.xlsx *.xls)")
        if file_name:
            self.txt_file_path.setText(file_name)

    def clear_cache_db(self):
        reply = QMessageBox.question(self, "Очистка кэша", "Полностью очистить базу кэша?",
                                     QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        if reply == QMessageBox.StandardButton.Yes:
            db_path = Path(sys.executable).parent / "parse_cache.db" if getattr(sys, 'frozen', False) else Path(
                __file__).parent / "parse_cache.db"
            if db_path.exists():
                try:
                    conn = sqlite3.connect(db_path)
                    conn.cursor().execute("DELETE FROM processed")
                    conn.commit()
                    conn.close()
                    self.lbl_status.setText("Статус: Кэш успешно очищен!")
                except Exception as e:
                    QMessageBox.critical(self, "Ошибка", f"Не удалось очистить БД: {e}")

    def start_scraping(self):
        excel_path = self.txt_file_path.text()
        if not os.path.exists(excel_path):
            QMessageBox.warning(self, "Ошибка", f"Файл {excel_path} не найден!")
            return

        selected = []
        if self.chk_dct.isChecked(): selected.append("dct-parts.ru")
        if self.chk_mixtcar.isChecked(): selected.append("mixtcar.ru")
        if self.chk_wilmart.isChecked(): selected.append("wilmart-sale.com")
        if self.chk_gkun.isChecked(): selected.append("gkunservice.ru")
        if self.chk_forkshop.isChecked(): selected.append("forkshop.ru")

        if not selected:
            QMessageBox.warning(self, "Внимание", "Выберите хотя бы один сайт!")
            return

        self.selected_sites_count = len(selected)
        self.processed_articles = 0
        self.total_articles = 0
        self.is_paused = False

        self.progress_bar.setValue(0)
        self.lbl_status.setText("Статус: Запуск подпроцесса...")

        self.btn_start.setEnabled(False)
        self.btn_clear_cache.setEnabled(False)
        self.btn_pause.setEnabled(True)
        self.btn_cancel.setEnabled(True)
        self.btn_pause.setText("⏸️ Пауза")

        # Очищаем или создаем пустой файл сессионного лога перед запуском
        log_path = Path(sys.executable).parent / "session_log.txt" if getattr(sys, 'frozen', False) else Path(
            __file__).parent / "session_log.txt"
        try:
            with open(log_path, "w", encoding="utf-8") as f:
                f.write(f"=== ЗАПУСК СЕССИИ ПАРСИНГА: {datetime.now()} ===\n")
        except:
            pass

        self.process = QProcess()
        self.process.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        self.process.readyReadStandardOutput.connect(self.handle_output)
        self.process.finished.connect(self.process_finished)

        sites_str = ",".join(selected)
        self.process.start(sys.executable, ["main.py", excel_path, sites_str])

    def handle_output(self):
        data = self.process.readAllStandardOutput().data().decode('utf-8', errors='ignore')

        # ЗАПИСЬ ВСЕХ СЫРЫХ ЛОГОВ (ВКЛЮЧАЯ СКРЫТЫЕ ОШИБКИ SCRAPY) В ФАЙЛ
        log_path = Path(sys.executable).parent / "session_log.txt" if getattr(sys, 'frozen', False) else Path(
            __file__).parent / "session_log.txt"
        try:
            with open(log_path, "a", encoding="utf-8") as f:
                f.write(data)
        except:
            pass

        for line in data.splitlines():
            clean_line = line.strip()
            if not clean_line:
                continue

            if "[TOTAL_ARTICLES]:" in clean_line:
                try:
                    self.total_articles = int(clean_line.split(":")[-1])
                    self.max_progress = self.total_articles * self.selected_sites_count
                    self.progress_bar.setMaximum(self.max_progress)
                    self.lbl_counter.setText(f"Отработано задач: 0 / {self.max_progress}")
                except:
                    pass

            elif "[PIPELINE] Marked processed:" in clean_line:
                self.increment_progress("Scrapy обрабатывает данные...")

            elif "[FORKSHOP] Ищем" in clean_line or "Результат:" in clean_line:
                if "Результат:" in clean_line:
                    self.increment_progress("Forkshop: Получена цена")

    def increment_progress(self, status_text):
        if self.processed_articles < self.progress_bar.maximum():
            self.processed_articles += 1
            self.progress_bar.setValue(self.processed_articles)
            self.lbl_counter.setText(f"Отработано задач: {self.processed_articles} / {self.progress_bar.maximum()}")
            self.lbl_status.setText(f"Статус: {status_text}")

    def toggle_pause(self):
        if self.process and self.process.state() == QProcess.ProcessState.Running:
            pid = self.process.processId()
            try:
                os_process = psutil.Process(pid)
                if not self.is_paused:
                    os_process.suspend()
                    self.is_paused = True
                    self.btn_pause.setText("▶️ Continuum")
                    self.lbl_status.setText("Статус: На паузе")
                else:
                    os_process.resume()
                    self.is_paused = False
                    self.btn_pause.setText("⏸️ Пауза")
                    self.lbl_status.setText("Статус: Выполнение...")
            except psutil.AccessDenied:
                QMessageBox.warning(self, "Ограничение ОС", "ОС запретила заморозку процесса.")
            except Exception as e:
                self.lbl_status.setText(f"Статус: Ошибка паузы {e}")

    def cancel_scraping(self):
        if self.process and self.process.state() == QProcess.ProcessState.Running:
            reply = QMessageBox.question(self, "Прерывание", "Остановить парсинг?",
                                         QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
            if reply == QMessageBox.StandardButton.Yes:
                if self.is_paused:
                    self.toggle_pause()
                self.process.kill()
                self.lbl_status.setText("Статус: Принудительно остановлен")

    def process_finished(self, exit_code, exit_status):
        self.btn_start.setEnabled(True)
        self.btn_clear_cache.setEnabled(True)
        self.btn_pause.setEnabled(False)
        self.btn_cancel.setEnabled(False)
        self.btn_pause.setText("⏸️ Пауза")

        if exit_status == QProcess.ExitStatus.NormalExit and exit_code == 0:
            self.lbl_status.setText("Статус: Завершено!")
            QMessageBox.information(self, "Готово",
                                    "Парсинг завершен! Проверьте папку исходного файла на наличие отчета.")
        else:
            self.lbl_status.setText(f"Статус: Код завершения {exit_code}")
            QMessageBox.critical(self, "Ошибка выполнения",
                                 "Фоновый процесс завершился со сбоем. Изучите файл 'session_log.txt'.")


# --- БЛОК РОУТИНГА ДЛЯ КРОСС-ПЛАТФОРМЕННОЙ СБОРКИ ---
if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "main.py":
        import traceback

        try:
            import asyncio
            import main as parser_backend
            from twisted.internet import reactor

            excel_arg = sys.argv[2] if len(sys.argv) > 2 else "Product_price_list.xlsx"
            sites_arg = sys.argv[3].split(",") if len(sys.argv) > 3 else []

            future = asyncio.ensure_future(parser_backend.main(excel_arg, sites_arg))


            def stop_reactor(fut):
                try:
                    # КРИТИЧНО: fut.result() извлекает скрытые ошибки из асинхронного таска
                    fut.result()
                except Exception as e:
                    # Если внутри main() произошла ошибка, записываем её в лог падения
                    crash_log_path = Path(sys.executable).parent / "backend_error.txt" if getattr(sys, 'frozen',
                                                                                                  False) else Path(
                        __file__).parent / "backend_error.txt"
                    with open(crash_log_path, "w", encoding="utf-8") as f:
                        traceback.print_exc(file=f)
                    sys.exit(1)  # Завершаем с кодом 1, чтобы GUI вывел предупреждение
                finally:
                    reactor.stop()


            future.add_done_callback(stop_reactor)
            reactor.run()

        except Exception as e:
            crash_log_path = Path(sys.executable).parent / "backend_error.txt" if getattr(sys, 'frozen',
                                                                                          False) else Path(
                __file__).parent / "backend_error.txt"
            with open(crash_log_path, "w", encoding="utf-8") as f:
                traceback.print_exc(file=f)
            sys.exit(1)

    else:
        app = QApplication(sys.argv)
        window = MainWindow()
        window.show()
        sys.exit(app.exec())