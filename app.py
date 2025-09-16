import geopandas as gpd
import requests
import streamlit as st
import folium
from streamlit_folium import st_folium
import pandas as pd
from shapely.geometry import Polygon
import altair as alt
import warnings

warnings.filterwarnings('ignore')

# Streamlit config
st.set_page_config(page_title="Solar Energy Potential – Hosur", layout="wide")

# --- Constants and Configuration ---
BBOX = {
    "north": 12.80,
    "south": 12.68,
    "east": 77.87,
    "west": 77.79
}
OVERPASS_URL = "http://overpass-api.de/api/interpreter"
NASA_POWER_URL = "https://power.larc.nasa.gov/api/temporal/climatology/point"
METRIC_CRS = "EPSG:32643"
GEOGRAPHIC_CRS = "EPSG:4326"
MIN_BUILDING_AREA_M2 = 20
MAX_BUILDING_AREA_M2 = 10000
DEFAULT_IRRADIANCE_KWH_M2_DAY = 5.77   # For Hosur (approximate)
DEFAULT_PANEL_EFFICIENCY = 0.18
DEFAULT_SYSTEM_DERATE = 0.75
DEFAULT_USABLE_ROOF_RATIO = 0.6
DEFAULT_ELECTRICITY_TARIFF_INR = 7.0
DEFAULT_CO2_FACTOR_KG_PER_KWH = 0.7
EQUIVALENT_TREES_CO2_FACTOR = 22  # kg CO2/tree/year

# --- App State ---
if 'map_key' not in st.session_state:
    st.session_state['map_key'] = 0
if 'map_center' not in st.session_state:
    st.session_state['map_center'] = None
if 'map_zoom' not in st.session_state:
    st.session_state['map_zoom'] = 16

# ------------------------------
# 1. Get rooftops using Overpass API directly
# ------------------------------
@st.cache_data
def get_rooftops_overpass():
    overpass_query = f"""
    [out:json][timeout:25];
    (
      way["building"]({BBOX['south']},{BBOX['west']},{BBOX['north']},{BBOX['east']});
      relation["building"]({BBOX['south']},{BBOX['west']},{BBOX['north']},{BBOX['east']});
    );
    out geom;
    """
    try:
        info_placeholder = st.empty()
        info_placeholder.info("Fetching building data from OpenStreetMap Overpass API...")
        response = requests.post(OVERPASS_URL, data=overpass_query, timeout=30)
        response.raise_for_status()
        data = response.json()
        if not data.get('elements'):
            st.warning("No building data found in this area.")
            return gpd.GeoDataFrame()
        geometries = []
        for element in data['elements']:
            try:
                if element['type'] == 'way' and 'geometry' in element:
                    coords = [(node['lon'], node['lat']) for node in element['geometry']]
                    if len(coords) >= 3:
                        if coords[0] != coords[-1]:
                            coords.append(coords[0])
                        geom = Polygon(coords)
                        if geom.is_valid and geom.area > 0:
                            geometries.append(geom)
            except Exception:
                continue  # Skip invalid geometries
        if not geometries:
            st.warning("No valid building geometries found.")
            return gpd.GeoDataFrame()
        gdf = gpd.GeoDataFrame(geometry=geometries, crs=GEOGRAPHIC_CRS)
        info_placeholder.success(f"✅ Successfully fetched {len(gdf)} buildings from Overpass API")
        gdf_original = gdf.copy()
        gdf = gdf.to_crs(crs=METRIC_CRS)
        gdf["area_m2"] = gdf.geometry.area
        gdf["geometry_original"] = gdf_original.geometry
        initial_count = len(gdf)
        gdf = gdf[gdf["area_m2"].between(MIN_BUILDING_AREA_M2, MAX_BUILDING_AREA_M2)]
        final_count = len(gdf)
        st.info(f"After filtering: {final_count} buildings (removed {initial_count - final_count} outliers)")
        gdf = gdf[["geometry", "geometry_original", "area_m2"]].reset_index(drop=True)
        return gdf
    except requests.exceptions.RequestException as e:
        st.error(f"Network error fetching buildings: {e}")
        return gpd.GeoDataFrame()
    except Exception as e:
        st.error(f"Error processing building data: {e}")
        return gpd.GeoDataFrame()

# ------------------------------
# 2. Sample data fallback
# ------------------------------
@st.cache_data
def create_sample_buildings():
    st.warning("Using sample building data for demonstration in Hosur.")
    buildings_data = [
        {"lat": 12.740, "lon": 77.835, "area": 150},
        {"lat": 12.745, "lon": 77.840, "area": 200},
        {"lat": 12.750, "lon": 77.830, "area": 120},
        {"lat": 12.755, "lon": 77.825, "area": 180},
        {"lat": 12.760, "lon": 77.820, "area": 250},
        {"lat": 12.770, "lon": 77.850, "area": 300},
        {"lat": 12.765, "lon": 77.842, "area": 160},
        {"lat": 12.772, "lon": 77.838, "area": 220},
        {"lat": 12.762, "lon": 77.833, "area": 190},
        {"lat": 12.755, "lon": 77.825, "area": 140},
    ]
    geometries = []
    areas = []
    for building in buildings_data:
        size = 0.0001
        lat, lon = building["lat"], building["lon"]
        square = Polygon([
            (lon - size, lat - size),
            (lon + size, lat - size),
            (lon + size, lat + size),
            (lon - size, lat + size),
            (lon - size, lat - size)
        ])
        geometries.append(square)
        areas.append(building["area"])
    gdf = gpd.GeoDataFrame(geometry=geometries, crs='EPSG:4326')
    gdf["area_m2"] = areas
    gdf["geometry_original"] = gdf.geometry.copy()
    return gdf

# ------------------------------
# 3. Get solar irradiance (with fallback)
# ------------------------------
@st.cache_data
def get_irradiance(lat, lon):
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        st.warning(f"Invalid coordinates: lat={lat}, lon={lon}. Using default irradiance.")
        return DEFAULT_IRRADIANCE_KWH_M2_DAY
    params = {
        'request': 'execute',
        'parameters': 'ALLSKY_SFC_SW_DWN',
        'community': 'RE',
        'longitude': lon,
        'latitude': lat,
        'format': 'JSON'
    }
    try:
        r = requests.get(NASA_POWER_URL, params=params, timeout=15)
        r.raise_for_status()
        data = r.json()
        if "properties" in data and "parameter" in data["properties"]:
            irradiance_mj = data['properties']['parameter']['ALLSKY_SFC_SW_DWN']['ANN']
            irradiance_kwh = irradiance_mj * 0.2778
            return irradiance_kwh
        else:
            st.warning(f"NASA API returned no data. Using default value ({DEFAULT_IRRADIANCE_KWH_M2_DAY} kWh/m²/day for Hosur).")
            return DEFAULT_IRRADIANCE_KWH_M2_DAY
    except requests.exceptions.RequestException:
        st.warning(f"Error fetching irradiance (network): Using default value ({DEFAULT_IRRADIANCE_KWH_M2_DAY} kWh/m²/day).")
        return DEFAULT_IRRADIANCE_KWH_M2_DAY
    except Exception:
        st.warning(f"Error processing irradiance data: Using default value ({DEFAULT_IRRADIANCE_KWH_M2_DAY} kWh/m²/day).")
        return DEFAULT_IRRADIANCE_KWH_M2_DAY

# ------------------------------
# 4. Main Application
# ------------------------------
def main():
    st.title("☀️ Solar Energy Potential – Hosur Demo")
    with st.spinner("Loading building data..."):
        gdf = get_rooftops_overpass()
        if gdf.empty:
            st.warning("Could not fetch real building data. Using sample data for demonstration.")
            gdf = create_sample_buildings()
    if gdf.empty:
        st.error("No building data available. Please check your internet connection.")
        st.stop()
    if "geometry_original" in gdf.columns:
        center_geom = gdf["geometry_original"].unary_union.centroid
    else:
        center_geom = gdf.geometry.unary_union.centroid
    lat, lon = center_geom.y, center_geom.x
    if st.session_state.map_center is None:
        st.session_state.map_center = [lat, lon]
    st.info(f"Analyzing {len(gdf)} buildings. Center coordinates: {lat:.4f}, {lon:.4f}")
    with st.spinner("Fetching solar irradiance data..."):
        irradiance = get_irradiance(lat, lon)
    st.success(f"Solar irradiance: {irradiance:.2f} kWh/m²/day")

    st.sidebar.header("⚙️ Analysis Parameters")
    panel_eff = st.sidebar.slider("Panel Efficiency", 0.10, 0.25, DEFAULT_PANEL_EFFICIENCY, 0.01, format="%.2f")
    system_derate = st.sidebar.slider("System Derate Factor (losses)", 0.50, 0.95, DEFAULT_SYSTEM_DERATE, 0.05, format="%.2f")
    usable_roof_ratio = st.sidebar.slider("Usable Roof Area Ratio", 0.30, 0.90, DEFAULT_USABLE_ROOF_RATIO, 0.05, format="%.2f")
    electricity_tariff = st.sidebar.number_input("Electricity Tariff (₹/kWh)", min_value=1.0, max_value=20.0, value=DEFAULT_ELECTRICITY_TARIFF_INR, step=0.5)
    co2_factor = st.sidebar.number_input("CO₂ Factor (kg/kWh)", min_value=0.1, max_value=1.5, value=DEFAULT_CO2_FACTOR_KG_PER_KWH, step=0.05)
    if st.sidebar.button("🔄 Recalculate Analysis"):
        st.session_state['map_key'] += 1
    annual_irr_kwh_m2 = irradiance * 365
    gdf["usable_area_m2"] = gdf["area_m2"] * usable_roof_ratio
    gdf["annual_kwh"] = gdf["usable_area_m2"] * annual_irr_kwh_m2 * panel_eff * system_derate
    gdf["annual_savings_inr"] = gdf["annual_kwh"] * electricity_tariff
    gdf["co2_savings_kg"] = gdf["annual_kwh"] * co2_factor

    st.subheader("🗺️ Interactive Rooftop Solar Potential Map")
    max_kwh = gdf["annual_kwh"].max()
    min_kwh = gdf["annual_kwh"].min()
    if max_kwh > min_kwh:
        bins = [min_kwh, min_kwh + (max_kwh - min_kwh) / 3, min_kwh + 2 * (max_kwh - min_kwh) / 3, max_kwh]
        labels = ['#d7191c', '#fdae61', '#1a9641']
        gdf['color'] = pd.cut(gdf['annual_kwh'], bins=bins, labels=labels, include_lowest=True).astype(str)
    else:
        gdf['color'] = '#1a9641'
    m = folium.Map(location=st.session_state.map_center, zoom_start=st.session_state.map_zoom)
    geom_col = "geometry_original" if "geometry_original" in gdf.columns else "geometry"
    gdf_display = gdf.set_geometry(geom_col)
    gdf_display['tooltip_area'] = gdf_display['area_m2'].apply(lambda x: f"{x:,.1f} m²")
    gdf_display['tooltip_usable_area'] = gdf_display['usable_area_m2'].apply(lambda x: f"{x:,.1f} m²")
    gdf_display['tooltip_kwh'] = gdf_display['annual_kwh'].apply(lambda x: f"{x:,.0f} kWh")
    gdf_display['tooltip_savings'] = gdf_display['annual_savings_inr'].apply(lambda x: f"₹{x:,.0f}")
    gdf_display['tooltip_co2'] = gdf_display['co2_savings_kg'].apply(lambda x: f"{x:,.0f} kg/year")
    tooltip_fields = ['tooltip_area', 'tooltip_usable_area', 'tooltip_kwh', 'tooltip_savings', 'tooltip_co2']
    map_gdf = gdf_display[[geom_col, 'color'] + tooltip_fields]
    geojson = folium.GeoJson(
        map_gdf,
        style_function=lambda feature: {
            'fillColor': feature['properties']['color'],
            'color': 'black',
            'weight': 1,
            'fillOpacity': 0.7
        },
        tooltip=folium.GeoJsonTooltip(
            fields=tooltip_fields,
            aliases=['Total Area:', 'Usable Area:', 'Annual Energy:', 'Annual Savings:', 'CO₂ Savings:'],
            style=("background-color: white; color: #333333; font-family: arial; font-size: 12px; padding: 10px;")
        ),
        name='Building Footprints'
    ).add_to(m)
    legend_html = '''
    <div style="position: fixed; 
                bottom: 50px; left: 50px; width: 220px; height: 100px; 
                background-color: white; border:2px solid grey; z-index:9999; 
                font-size:14px; padding: 10px; border-radius: 5px;">
    <b>Solar Potential</b><br>
    <i style="background:#d7191c; width: 20px; height: 20px; display: inline-block; vertical-align: middle;"></i> Low<br>
    <i style="background:#fdae61; width: 20px; height: 20px; display: inline-block; vertical-align: middle;"></i> Medium<br>
    <i style="background:#1a9641; width: 20px; height: 20px; display: inline-block; vertical-align: middle;"></i> High
    </div>
    '''
    m.get_root().html.add_child(folium.Element(legend_html))
    map_data = st_folium(m, width=800, height=600, key=f"map_{st.session_state['map_key']}")
    if map_data and map_data.get("center"):
        st.session_state["map_center"] = [map_data["center"]["lat"], map_data["center"]["lng"]]
    if map_data and map_data.get("zoom"):
        st.session_state["map_zoom"] = map_data["zoom"]

    st.subheader("📊 Summary Statistics")
    col1, col2, col3, col4 = st.columns(4)
    with col1:
        st.metric("Total Buildings", len(gdf))
        st.metric("Total Roof Area", f"{gdf['area_m2'].sum():,.0f} m²")
    with col2:
        st.metric("Total Annual Energy", f"{gdf['annual_kwh'].sum():,.0f} kWh")
        st.metric("Average per Building", f"{gdf['annual_kwh'].mean():,.0f} kWh")
    with col3:
        st.metric("Total Annual Savings", f"₹{gdf['annual_savings_inr'].sum():,.0f}")
        st.metric("Average per Building", f"₹{gdf['annual_savings_inr'].mean():,.0f}")
    with col4:
        st.metric("Total CO₂ Savings", f"{gdf['co2_savings_kg'].sum():,.0f} kg/year")
        st.metric("Equivalent Trees Planted", f"{int(gdf['co2_savings_kg'].sum() / EQUIVALENT_TREES_CO2_FACTOR):,}")

    st.subheader("📈 Analysis Charts")
    col1, col2 = st.columns(2)
    with col1:
        st.write("#### Rooftop Area vs. Energy Potential")
        chart = alt.Chart(gdf).mark_circle(size=60, opacity=0.7).encode(
            x=alt.X('area_m2', title='Rooftop Area (m²)'),
            y=alt.Y('annual_kwh', title='Annual Energy Potential (kWh)'),
            tooltip=[
                alt.Tooltip('area_m2', title='Area (m²)', format=',.0f'),
                alt.Tooltip('annual_kwh', title='Energy (kWh)', format=',.0f'),
                alt.Tooltip('annual_savings_inr', title='Savings (₹)', format=',.0f')
            ]
        ).properties(
            title='Each point represents a building'
        ).interactive()
        st.altair_chart(chart, use_container_width=True)
    with col2:
        st.write("#### Distribution of Energy Potential")
        hist_chart = alt.Chart(gdf).mark_bar(color='green', opacity=0.7).encode(
            alt.X('annual_kwh', bin=alt.Bin(maxbins=20), title='Annual Energy Potential (kWh)'),
            alt.Y('count()', title='Number of Buildings'),
            tooltip=[alt.X('annual_kwh', bin=True), 'count()']
        ).properties(
            title='Histogram of potential energy generation'
        )
        st.altair_chart(hist_chart, use_container_width=True)
    st.write("#### Financial Savings vs. Environmental Impact")
    scatter_chart = alt.Chart(gdf).mark_circle(size=60, opacity=0.7, color='orange').encode(
        x=alt.X('annual_savings_inr', title='Annual Savings (₹)'),
        y=alt.Y('co2_savings_kg', title='CO₂ Savings (kg/year)'),
        tooltip=[
            alt.Tooltip('annual_savings_inr', title='Savings (₹)', format=',.0f'),
            alt.Tooltip('co2_savings_kg', title='CO₂ Savings (kg)', format=',.0f'),
            alt.Tooltip('area_m2', title='Area (m²)', format=',.0f')
        ]
    ).properties(
        title='Each point represents a building'
    ).interactive()
    st.altair_chart(scatter_chart, use_container_width=True)

    
    # 8. Top Performers
    # ------------------------------
    if len(gdf) >= 5:
        st.subheader("🏆 Top Buildings by Solar Potential")
        st.info("💡 Select a building row number below to zoom on the map.")
        top_buildings_gdf = gdf.nlargest(min(10, len(gdf)), 'annual_kwh').copy().reset_index(drop=True)
        display_df = top_buildings_gdf[['area_m2', 'annual_kwh', 'annual_savings_inr', 'co2_savings_kg']].copy()
        display_df.index = range(1, len(display_df) + 1)
        display_df.columns = ['Area (m²)', 'Annual Energy (kWh)', 'Annual Savings (₹)', 'CO₂ Savings (kg)']

        st.dataframe(display_df.style.format("{:,.0f}"), use_container_width=True)

        selected_row_index = st.number_input(
            "🔎 Enter row number to zoom", min_value=1, max_value=len(display_df), step=1, key="selected_top_building_index"
        ) - 1

        if 0 <= selected_row_index < len(top_buildings_gdf):
            selected_building = top_buildings_gdf.iloc[selected_row_index]
            building_centroid = selected_building['geometry_original'].centroid
            st.session_state.map_center = [building_centroid.y, building_centroid.x]
            st.session_state.map_zoom = 19

    # ------------------------------
    # 9. Export Options
    # ------------------------------
    st.subheader("💾 Export Data")
    col1, col2, col3 = st.columns(3)
    with col1:
        export_df = gdf[['area_m2', 'usable_area_m2', 'annual_kwh', 'annual_savings_inr', 'co2_savings_kg']].copy()
        export_df.columns = ['Total_Area_m2', 'Usable_Area_m2', 'Annual_Energy_KWh', 'Annual_Savings_INR', 'CO2_Savings_kg']
        csv_data = export_df.to_csv(index=False)
        st.download_button(
            label="📄 Download CSV Report",
            data=csv_data,
            file_name=f"hosur_solar_analysis_{pd.Timestamp.now().strftime('%Y%m%d')}.csv",
            mime="text/csv"
        )
    with col2:
        geojson_gdf = gdf[['geometry_original', 'area_m2', 'usable_area_m2', 'annual_kwh', 'annual_savings_inr', 'co2_savings_kg']].copy()
        geojson_gdf = geojson_gdf.set_geometry('geometry_original')
        geojson_gdf = geojson_gdf.to_crs('EPSG:4326')
        geojson_str = geojson_gdf.to_json()
        st.download_button(
            label="🗺️ Download GeoJSON Report",
            data=geojson_str,
            file_name=f"hosur_solar_analysis_{pd.Timestamp.now().strftime('%Y%m%d')}.geojson",
            mime="application/geo+json"
        )
    with col3:
        summary_report = f"""
Solar Energy Analysis Summary - Hosur
Generated on: {pd.Timestamp.now().strftime('%Y-%m-%d %H:%M')}
Area Analyzed: Hosur City Sample
Buildings Analyzed: {len(gdf)}
Solar Irradiance: {irradiance:.2f} kWh/m²/day

TOTALS:
- Total Roof Area: {gdf['area_m2'].sum():,.0f} m²
- Usable Roof Area: {gdf['usable_area_m2'].sum():,.0f} m²
- Annual Energy Potential: {gdf['annual_kwh'].sum():,.0f} kWh
- Annual Cost Savings: ₹{gdf['annual_savings_inr'].sum():,.0f}
- Annual CO₂ Reduction: {gdf['co2_savings_kg'].sum():,.0f} kg

AVERAGES PER BUILDING:
- Average Roof Area: {gdf['area_m2'].mean():.0f} m²
- Average Energy Potential: {gdf['annual_kwh'].mean():,.0f} kWh/year
- Average Annual Savings: ₹{gdf['annual_savings_inr'].mean():,.0f}

Parameters Used:
- Panel Efficiency: {panel_eff*100:.0f}%
- System Efficiency (Derate): {system_derate*100:.0f}%
- Usable Roof Ratio: {usable_roof_ratio*100:.0f}%
- Electricity Tariff: ₹{electricity_tariff}/kWh
"""
        st.download_button(
            label="📋 Download Summary Report",
            data=summary_report,
            file_name=f"hosur_solar_summary_{pd.Timestamp.now().strftime('%Y%m%d')}.txt",
            mime="text/plain"
        )
    st.success("✅ Analysis completed successfully!")
    with st.expander("ℹ️ About This Analysis"):
        st.markdown("""
        **Data Sources:**
        - Building footprints: OpenStreetMap via Overpass API
        - Solar irradiance: NASA POWER API (with Hosur default fallback)
        **Assumptions:**
        - The parameters in the sidebar control the calculation.
        - Default values are based on common industry standards for this region.
        **About this App:**
        This application demonstrates how to fetch geospatial data, combine it with external APIs, perform calculations, and present the results in an interactive dashboard using Streamlit.
        **Installation Requirements:**
        ```
        pip install pandas geopandas shapely requests streamlit folium streamlit-folium altair
        ```
        **Note:** This analysis uses a sample area in Hosur. 
        Results are estimates and actual performance may vary based on 
        roof orientation, shading, local regulations, and other factors.
        """)

if __name__ == "__main__":
    main()
