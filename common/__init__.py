"""
Small helpers shared by the appointments, patients and workforce scripts
Author: Rob Porteous

    months.py      month sums, publication-page month names ("october-2026"), snapshot dates
    web.py         reading the links on an NHS England page, and downloading a file
    practices.py   practice and ICB names for display, the file-name version of a name, and
                   the practices for a benchmark page's drop-down
    dashboard.py   turning a template and a data bundle into one self-contained HTML page

The scripts are run directly (python <topic>/.../stepN_....py), so each one adds the project
root to sys.path before importing from here.
"""
