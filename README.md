# sitka-spruce


[![Version](https://img.shields.io/pypi/v/sitka_spruce.svg)](https://pypi.org/project/sitka_spruce)
[![Downloads](https://img.shields.io/pypi/dm/sitka_spruce.svg)](https://pypistats.org/packages/sitka_spruce)

Sitka Spruce is a general-purpose data browser for hierarchical
datasets stored in HDF5 files or Zarr stores.

While several tools exist for inspecting HDF5 files, we think there is
room for one more, especially one written with wxPython and aimed at
helping scientists explore and extract data from complex datasets.
The initial goals for sitka-spruce are:

  1. Support for both HDF5 (including NeXuS), and Zarr data.
  2. Interactive image displays and line plots for datasets using `wxmplot`.
  3. Support Table views.
  4. Support for displaying NDAttributes metadata from HDF5 files from Epics areaDetector.
  5. Being able to name and export arrays or slices of data for downstream applications.
  6. Able to be used either as a Stand-alone GUI or from a Jupyter Notebook.

Though Sitka is fairly new, and in an early release, all of these
goals are ready for tesning, comments, and suggestsions.

Last update 2026-November-29
