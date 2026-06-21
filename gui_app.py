import sys
import os
import sqlite3
from pathlib import Path
import psutil
import datetime

from PyQt6.QtWidgets import (
    QApplication,
    QMainWindow,
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QGridLayout,
    QPushButton,
    QFileDialog,
    QCheckBox,
    QProgressBar,
    QLabel,
    QLineEdit,
    QGroupBox,
    QMessageBox,
)
from PyQt6.QtCore import QProcess, Qt


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Web-Scraper by Lazarev Fyodor")
        self.setMinimumSize(600, 400)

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

        file_group = QGroupBox("Исходные данные")
        file_layout = QVBoxLayout()

        browse_layout = QHBoxLayout()
        self.txt_file_path = QLineEdit("Product_price_list.xlsx")
        btn_browse = QPushButton("Обзор...")
        btn_browse.clicked.connect(self.browse_file)
        browse_layout.addWidget(self.txt_file_path)
        browse_layout.addWidget(btn_browse)
        file_layout.addLayout(browse_layout)

        settings_layout = QHBoxLayout()

        self.txt_start_row = QLineEdit("2")
        self.txt_start_row.setFixedWidth(40)

        self.txt_article_col = QLineEdit("A")
        self.txt_article_col.setFixedWidth(40)

        self.txt_price_col = QLineEdit("B")
        self.txt_price_col.setFixedWidth(40)
        self.txt_price_col.setPlaceholderText("Нет")

        settings_layout.addWidget(QLabel("Строка начала данных:"))
        settings_layout.addWidget(self.txt_start_row)
        settings_layout.addWidget(QLabel("Колонка Артикул:"))
        settings_layout.addWidget(self.txt_article_col)
        settings_layout.addWidget(QLabel("Колонка Цена (необязательно):"))
        settings_layout.addWidget(self.txt_price_col)
        settings_layout.addStretch()

        file_layout.addLayout(settings_layout)
        file_group.setLayout(file_layout)
        main_layout.addWidget(file_group)

        sites_group = QGroupBox("Сайты для обработки")
        sites_layout = QGridLayout()
        self.chk_dct = QCheckBox("dct-parts.ru", checked=True)
        self.chk_mixtcar = QCheckBox("mixtcar.ru", checked=True)
        self.chk_wilmart = QCheckBox("wilmart-sale.com", checked=True)
        self.chk_forkshop = QCheckBox("forkshop.ru", checked=True)

        sites_layout.addWidget(self.chk_dct, 0, 0)
        sites_layout.addWidget(self.chk_mixtcar, 0, 1)
        sites_layout.addWidget(self.chk_wilmart, 1, 0)
        sites_layout.addWidget(self.chk_forkshop, 2, 0, 1, 2)
        sites_group.setLayout(sites_layout)
        main_layout.addWidget(sites_group)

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

        btn_layout = QHBoxLayout()
        self.btn_start = QPushButton("Старт")
        self.btn_pause = QPushButton("Пауза")
        self.btn_cancel = QPushButton("Отмена")
        self.btn_clear_cache = QPushButton("Очистить кэш")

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
        file_name, _ = QFileDialog.getOpenFileName(
            self, "Выберите файл артикулов", "", "Excel Files (*.xlsx *.xls)"
        )
        if file_name:
            self.txt_file_path.setText(file_name)

    def clear_cache_db(self):
        reply = QMessageBox.question(
            self,
            "Очистка кэша",
            "Полностью очистить базу кэша?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply == QMessageBox.StandardButton.Yes:
            db_path = (
                Path(sys.executable).parent / "parse_cache.db"
                if getattr(sys, "frozen", False)
                else Path(__file__).parent / "parse_cache.db"
            )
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

        start_row_str = self.txt_start_row.text().strip()
        if not start_row_str.isdigit() or int(start_row_str) < 1:
            QMessageBox.warning(
                self, "Ошибка", "Строка начала данных должна быть числом от 1 и больше!"
            )
            return

        art_col = self.txt_article_col.text().strip().upper()
        # if not art_col.isalpha():
        #     QMessageBox.warning(self, "Ошибка", "Колонка артикула должна содержать только буквы (например: A, B, C)!")
        #     return

        price_col = self.txt_price_col.text().strip().upper()
        # if price_col and not price_col.isalpha():
        #     QMessageBox.warning(self, "Ошибка", "Колонка цены должна содержать только буквы (или оставьте пустой)!")
        #     return

        selected = []
        if self.chk_dct.isChecked():
            selected.append("dct-parts.ru")
        if self.chk_mixtcar.isChecked():
            selected.append("mixtcar.ru")
        if self.chk_wilmart.isChecked():
            selected.append("wilmart-sale.com")
        if self.chk_forkshop.isChecked():
            selected.append("forkshop.ru")

        if not selected:
            QMessageBox.warning(self, "Внимание", "Выберите хотя бы один сайт!")
            return

        self.selected_sites_count = len(selected)
        self.processed_articles = 0
        self.total_articles = 0
        self.is_paused = False

        self.progress_bar.setValue(0)
        self.lbl_status.setText("Статус: Подготовка к запуску...")

        self.btn_start.setEnabled(False)
        self.btn_clear_cache.setEnabled(False)
        self.btn_pause.setEnabled(True)
        self.btn_cancel.setEnabled(True)
        self.btn_pause.setText("Пауза")

        log_path = (
            Path(sys.executable).parent / "session_log.txt"
            if getattr(sys, "frozen", False)
            else Path(__file__).parent / "session_log.txt"
        )
        try:
            with open(log_path, "w", encoding="utf-8") as f:
                f.write(f"Start parsing session: {datetime.now()}\n")
        except:  # noqa:
            pass

        self.process = QProcess()
        self.process.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        self.process.readyReadStandardOutput.connect(self.handle_output)
        self.process.finished.connect(self.process_finished)

        sites_str = ",".join(selected)

        args = [
            "main.py",
            excel_path,
            sites_str,
            art_col,
            price_col if price_col else "NONE",
            start_row_str,
        ]
        self.process.start(sys.executable, args)

    def handle_output(self):
        data = (
            self.process.readAllStandardOutput().data().decode("utf-8", errors="ignore")
        )
        log_path = (
            Path(sys.executable).parent / "session_log.txt"
            if getattr(sys, "frozen", False)
            else Path(__file__).parent / "session_log.txt"
        )
        try:
            with open(log_path, "a", encoding="utf-8") as f:
                f.write(data)
        except:  # noqa:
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
                    self.lbl_counter.setText(
                        f"Отработано задач: 0 / {self.max_progress}"
                    )
                except:  # noqa:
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
            self.lbl_counter.setText(
                f"Отработано задач: "
                f"{self.processed_articles} / {self.progress_bar.maximum()}"
            )
            self.lbl_status.setText(f"Статус: {status_text}")

    def toggle_pause(self):
        if self.process and self.process.state() == QProcess.ProcessState.Running:
            pid = self.process.processId()
            try:
                os_process = psutil.Process(pid)
                if not self.is_paused:
                    os_process.suspend()
                    self.is_paused = True
                    self.btn_pause.setText("Продолжить")
                    self.lbl_status.setText("Статус: На паузе")
                else:
                    os_process.resume()
                    self.is_paused = False
                    self.btn_pause.setText("Пауза")
                    self.lbl_status.setText("Статус: Выполнение...")
            except psutil.AccessDenied:
                QMessageBox.warning(
                    self, "Ограничение ОС", "ОС запретила заморозку процесса."
                )
            except Exception as e:
                self.lbl_status.setText(f"Статус: Ошибка паузы {e}")

    def cancel_scraping(self):
        if self.process and self.process.state() == QProcess.ProcessState.Running:
            reply = QMessageBox.question(
                self,
                "Прерывание",
                "Остановить парсинг?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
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
        self.btn_pause.setText("Пауза")

        if exit_status == QProcess.ExitStatus.NormalExit and exit_code == 0:
            self.lbl_status.setText("Статус: Завершено!")
            QMessageBox.information(
                self,
                "Готово",
                "Парсинг завершен! Проверьте папку исходного файла на наличие отчета.",
            )
        else:
            self.lbl_status.setText(f"Статус: Код завершения {exit_code}")
            QMessageBox.critical(
                self,
                "Ошибка выполнения",
                "Фоновый процесс завершился со сбоем. Изучите файл 'session_log.txt'.",
            )


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "main.py":
        import traceback

        try:
            import asyncio
            import main as parser_backend
            from twisted.internet import reactor

            excel_arg = sys.argv[2] if len(sys.argv) > 2 else "Product_price_list.xlsx"
            sites_arg = (
                sys.argv[3].split(",") if len(sys.argv) > 3 and sys.argv[3] else []
            )
            art_col_arg = sys.argv[4] if len(sys.argv) > 4 else "A"
            price_col_arg = sys.argv[5] if len(sys.argv) > 5 else "NONE"
            try:
                start_row_arg = int(sys.argv[6]) if len(sys.argv) > 6 else 2
            except ValueError:
                start_row_arg = 2

            future = asyncio.ensure_future(
                parser_backend.main(
                    excel_arg, sites_arg, art_col_arg, price_col_arg, start_row_arg
                )
            )

            def stop_reactor(fut):
                try:
                    fut.result()
                except Exception:  # noqa:
                    crash_log_path = (
                        Path(sys.executable).parent / "backend_error.txt"
                        if getattr(sys, "frozen", False)
                        else Path(__file__).parent / "backend_error.txt"
                    )
                    with open(crash_log_path, "w", encoding="utf-8") as f:
                        traceback.print_exc(file=f)
                    sys.exit(1)
                finally:
                    reactor.stop()

            future.add_done_callback(stop_reactor)
            reactor.run()

        except Exception as e:  # noqa:
            crash_log_path = (
                Path(sys.executable).parent / "backend_error.txt"
                if getattr(sys, "frozen", False)
                else Path(__file__).parent / "backend_error.txt"
            )
            with open(crash_log_path, "w", encoding="utf-8") as f:
                traceback.print_exc(file=f)
            sys.exit(1)

    else:
        app = QApplication(sys.argv)
        window = MainWindow()
        window.show()
        sys.exit(app.exec())
