.PHONY: build

build:
	pip install -r requirements.txt
	pyinstaller --noconsole \
			--icon="icons/icon_macos.icns" \
			--noconfirm \
            --onefile \
            --clean \
            --name="WebScraper" \
            --collect-all playwright \
            --collect-all spiders \
            --hidden-import=pipelines \
            --hidden-import=cache \
            --hidden-import=psutil \
            --hidden-import=pandas \
            gui_app.py


dep:
	pip freeze > requirements.txt