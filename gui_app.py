import sys
import os
import sqlite3
from pathlib import Path
import psutil  # Для управления паузой подпроцесса

from PyQt6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QGridLayout, QPushButton, QFileDialog, QCheckBox, QProgressBar,
    QLabel, QLineEdit, QGroupBox, QTextEdit, QMessageBox
)
from PyQt6.QtCore import QProcess, Qt


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Панель управления Парсингом Прайсов")
        self.setMinimumSize(700, 550)

        self.process = None
        self.is_paused = False

        # Переменные для расчета прогресса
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
        self.lbl_counter = QLabel("Отработано артикулов: 0 / 0")
        self.progress_bar = QProgressBar()
        self.progress_bar.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_status = QLabel("Статус: Ожидание запуска")

        progress_layout.addWidget(self.lbl_counter)
        progress_layout.addWidget(self.progress_bar)
        progress_layout.addWidget(self.lbl_status)
        progress_group.setLayout(progress_layout)
        main_layout.addWidget(progress_group)

        # 4. Консоль логов
        self.log_console = QTextEdit()
        self.log_console.setReadOnly(True)
        main_layout.addWidget(QLabel("Лог работы парсера:"))
        main_layout.addWidget(self.log_console)

        # 5. Кнопки управления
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
            db_path = Path(__file__).parent / "parse_cache.db"
            if db_path.exists():
                try:
                    conn = sqlite3.connect(db_path)
                    conn.cursor().execute("DELETE FROM processed")
                    conn.commit()
                    conn.close()
                    self.log_console.append("🧹 Кэш успешно очищен!")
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

        self.log_console.clear()
        self.progress_bar.setValue(0)
        self.lbl_status.setText("Статус: Запуск подпроцесса...")

        # Настройка кнопок
        self.btn_start.setEnabled(False)
        self.btn_clear_cache.setEnabled(False)
        self.btn_pause.setEnabled(True)
        self.btn_cancel.setEnabled(True)
        self.btn_pause.setText("⏸️ Пауза")

        # Инициализируем QProcess
        self.process = QProcess()
        self.process.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        self.process.readyReadStandardOutput.connect(self.handle_output)
        self.process.finished.connect(self.process_finished)

        # Запускаем скрипт main.py, используя текущий интерпретатор Python
        sites_str = ",".join(selected)
        self.process.start(sys.executable, ["main.py", excel_path, sites_str])

    def handle_output(self):
        """Чтение логов из запущенного процесса в реальном времени"""
        data = self.process.readAllStandardOutput().data().decode('utf-8', errors='ignore')
        for line in data.splitlines():
            clean_line = line.strip()
            if not clean_line:
                continue

            # Выводим лог в текстовое поле
            self.log_console.append(clean_line)

            # Парсинг общего количества артикулов
            if "[TOTAL_ARTICLES]:" in clean_line:
                try:
                    self.total_articles = int(clean_line.split(":")[-1])
                    # Общий прогресс = Кол-во артикулов * Кол-во выбранных сайтов
                    self.max_progress = self.total_articles * self.selected_sites_count
                    self.progress_bar.setMaximum(self.max_progress)
                    self.lbl_counter.setText(f"Отработано задач: 0 / {self.max_progress}")
                except:
                    pass

            # Шаг прогресса Scrapy (из вашего pipelines.py)
            elif "[PIPELINE] Marked processed:" in clean_line:
                self.increment_progress("Scrapy обрабатывает данные...")

            # Шаг прогресса Playwright (из forkshop_parser.py)
            elif "[FORKSHOP] Обработка" in clean_line or "Результат:" in clean_line:
                if "Результат:" in clean_line:
                    self.increment_progress("Forkshop: Получена цена")

    def increment_progress(self, status_text):
        if self.processed_articles < self.progress_bar.maximum():
            self.processed_articles += 1
            self.progress_bar.setValue(self.processed_articles)
            self.lbl_counter.setText(f"Отработано задач: {self.processed_articles} / {self.progress_bar.maximum()}")
            self.lbl_status.setText(f"Статус: {status_text}")

    def toggle_pause(self):
        """Приостановка и продолжение процесса на уровне ОС"""
        if self.process and self.process.state() == QProcess.ProcessState.Running:
            pid = self.process.processId()
            try:
                os_process = psutil.Process(pid)
                if not self.is_paused:
                    os_process.suspend()  # Замораживаем процесс
                    self.is_paused = True
                    self.btn_pause.setText("▶️ Продолжить")
                    self.lbl_status.setText("Статус: На паузе (процесс заморожен)")
                    self.log_console.append("\n⏸️ Парсинг приостановлен операционной системой.")
                else:
                    os_process.resume()  # Размораживаем процесс
                    self.is_paused = False
                    self.btn_pause.setText("⏸️ Пауза")
                    self.lbl_status.setText("Статус: Выполнение...")
                    self.log_console.append("\n▶️ Парсинг возобновлен.")
            except Exception as e:
                self.log_console.append(f"\n❌ Ошибка управления паузой: {e}")

    def cancel_scraping(self):
        if self.process and self.process.state() == QProcess.ProcessState.Running:
            reply = QMessageBox.question(self, "Прерывание",
                                         "Вы действительно хотите принудительно остановить парсинг?",
                                         QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
            if reply == QMessageBox.StandardButton.Yes:
                if self.is_paused:
                    # Обязательно снимаем с паузы перед уничтожением, иначе процесс останется зомби
                    self.toggle_pause()
                self.process.kill()  # Жестко убиваем процесс
                self.lbl_status.setText("Статус: Принудительно остановлен")

    def process_finished(self, exit_code, exit_status):
        self.btn_start.setEnabled(True)
        self.btn_clear_cache.setEnabled(True)
        self.btn_pause.setEnabled(False)
        self.btn_cancel.setEnabled(False)
        self.btn_pause.setText("⏸️ Пауза")

        if exit_status == QProcess.ExitStatus.NormalExit and exit_code == 0:
            self.lbl_status.setText("Статус: Успешно завершено!")
            QMessageBox.information(self, "Готово", "Парсинг успешно завершен! Результаты сохранены.")
        else:
            self.lbl_status.setText(f"Статус: Процесс завершился с кодом {exit_code}")


if __name__ == "__main__":
    app = QApplication(sys.argv)
    window = MainWindow()
    window.show()
    sys.exit(app.exec())