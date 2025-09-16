# Solar Energy Potential – Hosur Demo

This is a Streamlit-based interactive web application to analyze rooftop solar energy potential in Hosur city using OpenStreetMap building footprints and NASA POWER solar irradiance data.

## Features

- Fetches building footprints directly from OpenStreetMap Overpass API within Hosur bounding box.
- Calculates rooftop areas, solar energy potential, annual savings, and CO₂ reduction.
- Interactive map visualization with color-coded solar potential.
- Summary statistics and Altair charts for data insights.
- Export options:
  - CSV report with detailed building-level solar potential data.
  - GeoJSON file including building geometries and attributes for GIS or Tableau visualization.
  - Plain text summary report with totals and average metrics.
- Adjustable analysis parameters in sidebar (panel efficiency, system derate, usable roof ratio, electricity tariff, CO₂ factor).
- Fallback to sample buildings if live data is unavailable.

## Installation

Make sure you have Python 3.7+ installed. Then install dependencies:

pip install -r requirements.txt(to install all the requried packages)