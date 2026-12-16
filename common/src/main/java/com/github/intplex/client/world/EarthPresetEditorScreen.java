package com.github.intplex.client.world;

import com.github.intplex.earth.EarthGenConfig;
import com.github.intplex.earth.biome.BiomeIntegrationMode;
import com.github.intplex.earth.biome.EcoregionBiomeSource;
import com.github.intplex.earth.terrain.EarthAquiferMode;
import com.github.intplex.earth.terrain.EarthGenerationProfile;
import com.github.intplex.earth.terrain.EarthWorldgenToggles;
import com.github.intplex.earth.terrain.InlandWaterSettings;
import com.github.intplex.earth.terrain.TerrainHeightMode;
import dev.architectury.platform.Platform;
import java.util.ArrayList;
import java.util.List;
import java.util.Locale;
import java.util.OptionalDouble;
import java.util.OptionalInt;
import net.minecraft.client.input.MouseButtonEvent;
import net.minecraft.util.FormattedCharSequence;
import net.minecraft.client.gui.GuiGraphics;
import net.minecraft.client.gui.components.AbstractSliderButton;
import net.minecraft.client.gui.components.AbstractWidget;
import net.minecraft.client.gui.components.Button;
import net.minecraft.client.gui.components.CycleButton;
import net.minecraft.client.gui.components.EditBox;
import net.minecraft.client.gui.components.Tooltip;
import net.minecraft.client.gui.screens.Screen;
import net.minecraft.client.gui.screens.worldselection.CreateWorldScreen;
import net.minecraft.client.gui.screens.worldselection.WorldCreationContext;
import net.minecraft.core.Registry;
import net.minecraft.core.registries.Registries;
import net.minecraft.network.chat.CommonComponents;
import net.minecraft.network.chat.Component;
import net.minecraft.world.level.biome.BiomeSource;
import net.minecraft.world.level.dimension.DimensionType;
import net.minecraft.world.level.dimension.LevelStem;
import net.minecraft.world.level.levelgen.NoiseBasedChunkGenerator;

public final class EarthPresetEditorScreen extends Screen {
    private static final List<Integer> SUPPORTED_ZOOMS = supportedZooms();
    private static final Component TITLE = Component.translatable("terrarium_expanded.customize.earth.title");
    private static final Component ZOOM_LABEL = Component.translatable("terrarium_expanded.customize.earth.zoom");
    private static final Component MAX_MOUNTAIN_LABEL = Component.translatable("terrarium_expanded.customize.earth.max_mountain_y");
    private static final Component OCEAN_DEPTH_LABEL = Component.translatable("terrarium_expanded.customize.earth.ocean_floor_y");
    private static final Component SEA_LEVEL_LABEL = Component.translatable("terrarium_expanded.customize.earth.sea_level");
    private static final Component BELOW_SEA_HEIGHT_MODE_LABEL =
        Component.translatable("terrarium_expanded.customize.earth.below_sea_height_mode");
    private static final Component ABOVE_SEA_HEIGHT_MODE_LABEL =
        Component.translatable("terrarium_expanded.customize.earth.above_sea_height_mode");
    private static final Component SPAWN_LATITUDE_LABEL =
        Component.translatable("terrarium_expanded.customize.earth.spawn_latitude");
    private static final Component SPAWN_LONGITUDE_LABEL =
        Component.translatable("terrarium_expanded.customize.earth.spawn_longitude");
    private static final Component TERRAIN_BASE_URL_LABEL =
        Component.translatable("terrarium_expanded.customize.earth.terrain_base_url");
    private static final Component BIOMES_BASE_URL_LABEL =
        Component.translatable("terrarium_expanded.customize.earth.biomes_base_url");
    private static final Component SURFACE_WATER_BASE_URL_LABEL =
        Component.translatable("terrarium_expanded.customize.earth.surface_water_base_url");
    private static final Component TERRAIN_FIXES_LABEL =
        Component.translatable("terrarium_expanded.customize.earth.terrain_fixes");
    private static final Component BIOME_INTEGRATION_LABEL =
        Component.translatable("terrarium_expanded.customize.earth.biome_integration");
    private static final Component BIOMES_O_PLENTY_MISSING_WARNING =
        Component.translatable("terrarium_expanded.customize.earth.biome_integration.bop_missing");
    private static final Component REGIONS_UNEXPLORED_MISSING_WARNING =
        Component.translatable("terrarium_expanded.customize.earth.biome_integration.regions_unexplored_missing");
    private static final Component NATURES_SPIRIT_MISSING_WARNING =
        Component.translatable("terrarium_expanded.customize.earth.biome_integration.natures_spirit_missing");
    private static final Component TOGGLES_HEADER =
        Component.translatable("terrarium_expanded.customize.earth.generation_settings");
    private static final Component CAVES_LABEL = Component.translatable("terrarium_expanded.customize.earth.caves");
    private static final Component CANYONS_LABEL = Component.translatable("terrarium_expanded.customize.earth.canyons");
    private static final Component EXTRA_UNDERGROUND_LABEL =
        Component.translatable("terrarium_expanded.customize.earth.extra_underground");
    private static final Component CAVE_FLUIDS_LABEL =
        Component.translatable("terrarium_expanded.customize.earth.cave_fluids");
    private static final Component VILLAGES_LABEL = Component.translatable("terrarium_expanded.customize.earth.villages");
    private static final Component WORLD_BORDER_LABEL =
        Component.translatable("terrarium_expanded.customize.earth.world_border");
    private static final Component WATER_SUPPRESSION_LABEL =
        Component.translatable("terrarium_expanded.customize.earth.water_suppression");
    private static final Component WATER_INFILL_LABEL =
        Component.translatable("terrarium_expanded.customize.earth.water_infill");
    private static final Component INVALID_URL_INPUT =
        Component.translatable("terrarium_expanded.customize.earth.invalid_url_input");
    private static final Component INVALID_GEO_INPUT =
        Component.translatable(
            "terrarium_expanded.customize.earth.invalid_geo_input",
            -EarthGenConfig.MAX_MERCATOR_LATITUDE,
            EarthGenConfig.MAX_MERCATOR_LATITUDE,
            EarthGenConfig.MIN_LONGITUDE,
            EarthGenConfig.MAX_LONGITUDE
        );

    private static final int ROW_HEIGHT = 20;
    private static final int ROW_GAP = 4;
    private static final int SECTION_GAP = 12;
    private static final int LABEL_GAP = 10;

    private final CreateWorldScreen parent;
    private final boolean biomesOPlentyLoaded;
    private final boolean regionsUnexploredLoaded;
    private final boolean naturesSpiritLoaded;
    private final String biomesOPlentyVersion;
    private final String regionsUnexploredVersion;
    private final String naturesSpiritVersion;
    private final int maxTerrainYLimit;

    private int selectedZoom;
    private int selectedMaxMountainY;
    private int selectedOceanFloorY;
    private int selectedSeaLevel;
    private TerrainHeightMode selectedBelowSeaHeightMode;
    private TerrainHeightMode selectedAboveSeaHeightMode;
    private double selectedSpawnLatitude;
    private double selectedSpawnLongitude;
    private InlandWaterSettings selectedInlandWater;
    private String selectedTerrainBaseUrl;
    private String selectedBiomesBaseUrl;
    private String selectedSurfaceWaterBaseUrl;
    private String selectedTerrainFixes;
    private BiomeIntegrationMode selectedBiomeIntegration;
    private boolean selectedCaves;
    private boolean selectedCanyons;
    private boolean selectedExtraUnderground;
    private EarthAquiferMode selectedAquiferMode;
    private boolean selectedVillages;
    private boolean selectedWorldBorder;

    private CycleButton<Integer> zoomButton;
    private CycleButton<BiomeIntegrationMode> biomeIntegrationButton;
    private EditBox maxMountainYBox;
    private EditBox oceanFloorYBox;
    private SeaLevelSlider seaLevelSlider;
    private CycleButton<TerrainHeightMode> belowSeaHeightModeButton;
    private CycleButton<TerrainHeightMode> aboveSeaHeightModeButton;
    private EditBox spawnLatitudeBox;
    private EditBox spawnLongitudeBox;
    private EditBox terrainBaseUrlBox;
    private EditBox biomesBaseUrlBox;
    private EditBox surfaceWaterBaseUrlBox;
    private CycleButton<String> terrainFixesButton;
    private CycleButton<Boolean> cavesButton;
    private CycleButton<Boolean> villagesButton;
    private CycleButton<Boolean> canyonsButton;
    private CycleButton<EarthAquiferMode> aquifersButton;
    private CycleButton<Boolean> extraUndergroundButton;
    private CycleButton<Boolean> worldBorderButton;
    private CycleButton<Boolean> waterSuppressionButton;
    private CycleButton<Boolean> waterInfillButton;
    private Button doneButton;
    private Component validationMessage;
    private ValidationKind validationKind = ValidationKind.NONE;

    private int fullWidth;
    private int halfWidth;
    private int leftX;
    private int rightX;
    private int scrollbarX;

    private int titleY;
    private int contentTop;
    private int viewportTop;
    private int viewportBottom;
    private int buttonY;

    private int zoomRowY;
    private int biomeIntegrationLabelY;
    private int biomeIntegrationRowY;
    private int worldSizeInfoY;
    private int scaleInfoY;
    private int heightValidationY;
    private int shapeLabelY;
    private int shapeRowY;
    private int seaLevelLabelY;
    private int seaLevelRowY;
    private int seaLevelInfoY;
    private int heightModeLabelY;
    private int heightModeRowY;
    private int spawnLabelY;
    private int spawnRowY;
    private int terrainUrlLabelY;
    private int terrainUrlRowY;
    private int biomesUrlLabelY;
    private int biomesUrlRowY;
    private int waterUrlLabelY;
    private int waterUrlRowY;
    private int terrainFixesLabelY;
    private int terrainFixesRowY;
    private int togglesHeaderY;
    private int toggleRow1Y;
    private int toggleRow2Y;
    private int toggleRow3Y;
    private int toggleRow4Y;
    private int contentHeight;

    private int scrollOffset;
    private int maxScroll;
    private boolean draggingScrollbar;

    private EarthPresetEditorScreen(CreateWorldScreen parent, PresetSettings initialSettings) {
        super(TITLE);
        this.parent = parent;
        this.biomesOPlentyLoaded = isModLoadedSafely("biomesoplenty");
        this.regionsUnexploredLoaded = isModLoadedSafely("regions_unexplored");
        this.naturesSpiritLoaded = isModLoadedSafely("natures_spirit");
        this.biomesOPlentyVersion = modVersionSafely("biomesoplenty");
        this.regionsUnexploredVersion = modVersionSafely("regions_unexplored");
        this.naturesSpiritVersion = modVersionSafely("natures_spirit");
        this.maxTerrainYLimit = initialSettings.maxTerrainYLimit();
        EarthGenConfig.setActiveMaxTerrainY(maxTerrainYLimit);
        this.selectedZoom = EarthGenConfig.validateZoom(initialSettings.zoom());
        this.selectedMaxMountainY = clamp(initialSettings.maxMountainY(), EarthGenConfig.MIN_SEA_LEVEL + 1, maxTerrainYLimit);
        this.selectedOceanFloorY = clamp(initialSettings.oceanFloorY(), EarthGenConfig.MIN_TERRAIN_Y, selectedMaxMountainY - 2);
        this.selectedSeaLevel = clamp(initialSettings.seaLevel(), selectedOceanFloorY + 1, selectedMaxMountainY - 1);
        this.selectedBelowSeaHeightMode = TerrainHeightMode.normalize(initialSettings.belowSeaHeightMode());
        this.selectedAboveSeaHeightMode = TerrainHeightMode.normalize(initialSettings.aboveSeaHeightMode());
        this.selectedSpawnLatitude = initialSettings.spawnLatitude();
        this.selectedSpawnLongitude = initialSettings.spawnLongitude();
        this.selectedInlandWater = initialSettings.inlandWater();
        this.selectedTerrainBaseUrl = initialSettings.terrainBaseUrl();
        this.selectedBiomesBaseUrl = initialSettings.biomesBaseUrl();
        this.selectedSurfaceWaterBaseUrl = initialSettings.surfaceWaterBaseUrl();
        this.selectedTerrainFixes = initialSettings.terrainFixes();
        this.selectedBiomeIntegration = initialSettings.biomeIntegration();
        EarthWorldgenToggles toggles = initialSettings.worldgenToggles();
        this.selectedCaves = toggles.caves();
        this.selectedCanyons = toggles.canyons();
        this.selectedExtraUnderground = toggles.extraUnderground();
        this.selectedAquiferMode = EarthAquiferMode.from(toggles);
        this.selectedVillages = toggles.villages();
        this.selectedWorldBorder = initialSettings.worldBorder();
    }

    public static Screen create(CreateWorldScreen parent, WorldCreationContext context) {
        return new EarthPresetEditorScreen(parent, resolveCurrentSettings(context));
    }

    @Override
    protected void init() {
        layoutScreen();

        zoomButton = CycleButton.<Integer>builder(value -> Component.literal(Integer.toString(value)), Integer.valueOf(selectedZoom))
            .withValues(SUPPORTED_ZOOMS)
            .create(leftX, zoomRowY, fullWidth, ROW_HEIGHT, ZOOM_LABEL, (button, value) -> {
                selectedZoom = value.intValue();
                updateValidationState();
            });
        zoomButton.setValue(selectedZoom);
        addRenderableWidget(zoomButton);

        biomeIntegrationButton = CycleButton.<BiomeIntegrationMode>builder(this::biomeIntegrationModeLabel, selectedBiomeIntegration)
            .withValues(List.of(
                BiomeIntegrationMode.AUTO,
                BiomeIntegrationMode.VANILLA,
                BiomeIntegrationMode.BIOMES_O_PLENTY,
                BiomeIntegrationMode.REGIONS_UNEXPLORED,
                BiomeIntegrationMode.NATURES_SPIRIT
            ))
            .create(leftX, biomeIntegrationRowY, halfWidth, ROW_HEIGHT, BIOME_INTEGRATION_LABEL, (button, value) -> {
                selectedBiomeIntegration = value;
                updateValidationState();
            });
        biomeIntegrationButton.setValue(selectedBiomeIntegration);
        addRenderableWidget(biomeIntegrationButton);

        maxMountainYBox = new EditBox(font, leftX, shapeRowY, halfWidth, ROW_HEIGHT, MAX_MOUNTAIN_LABEL);
        maxMountainYBox.setValue(Integer.toString(selectedMaxMountainY));
        maxMountainYBox.setResponder(ignored -> updateValidationState());
        addRenderableWidget(maxMountainYBox);

        oceanFloorYBox = new EditBox(font, rightX, shapeRowY, halfWidth, ROW_HEIGHT, OCEAN_DEPTH_LABEL);
        oceanFloorYBox.setValue(Integer.toString(selectedOceanFloorY));
        oceanFloorYBox.setResponder(ignored -> updateValidationState());
        addRenderableWidget(oceanFloorYBox);

        seaLevelSlider = new SeaLevelSlider(
            leftX,
            seaLevelRowY,
            fullWidth,
            ROW_HEIGHT,
            selectedOceanFloorY + 1,
            selectedMaxMountainY - 1,
            selectedSeaLevel
        );
        seaLevelSlider.setUpdateListener(value -> {
            selectedSeaLevel = value.intValue();
            updateValidationState();
        });
        addRenderableWidget(seaLevelSlider);

        belowSeaHeightModeButton = CycleButton.<TerrainHeightMode>builder(this::heightModeLabel, selectedBelowSeaHeightMode)
            .withValues(List.of(TerrainHeightMode.values()))
            .displayOnlyValue()
            .create(leftX, heightModeRowY, halfWidth, ROW_HEIGHT, BELOW_SEA_HEIGHT_MODE_LABEL, (button, value) -> {
                selectedBelowSeaHeightMode = value;
                updateValidationState();
            });
        belowSeaHeightModeButton.setValue(selectedBelowSeaHeightMode);
        addRenderableWidget(belowSeaHeightModeButton);

        aboveSeaHeightModeButton = CycleButton.<TerrainHeightMode>builder(this::heightModeLabel, selectedAboveSeaHeightMode)
            .withValues(List.of(TerrainHeightMode.values()))
            .displayOnlyValue()
            .create(rightX, heightModeRowY, halfWidth, ROW_HEIGHT, ABOVE_SEA_HEIGHT_MODE_LABEL, (button, value) -> {
                selectedAboveSeaHeightMode = value;
                updateValidationState();
            });
        aboveSeaHeightModeButton.setValue(selectedAboveSeaHeightMode);
        addRenderableWidget(aboveSeaHeightModeButton);

        spawnLatitudeBox = new EditBox(font, leftX, spawnRowY, halfWidth, ROW_HEIGHT, SPAWN_LATITUDE_LABEL);
        spawnLatitudeBox.setValue(Double.toString(selectedSpawnLatitude));
        spawnLatitudeBox.setResponder(ignored -> updateValidationState());
        addRenderableWidget(spawnLatitudeBox);

        spawnLongitudeBox = new EditBox(font, rightX, spawnRowY, halfWidth, ROW_HEIGHT, SPAWN_LONGITUDE_LABEL);
        spawnLongitudeBox.setValue(Double.toString(selectedSpawnLongitude));
        spawnLongitudeBox.setResponder(ignored -> updateValidationState());
        addRenderableWidget(spawnLongitudeBox);

        terrainBaseUrlBox = new EditBox(font, leftX, terrainUrlRowY, fullWidth, ROW_HEIGHT, TERRAIN_BASE_URL_LABEL);
        terrainBaseUrlBox.setMaxLength(512);
        terrainBaseUrlBox.setValue(selectedTerrainBaseUrl);
        terrainBaseUrlBox.setResponder(ignored -> updateValidationState());
        addRenderableWidget(terrainBaseUrlBox);

        biomesBaseUrlBox = new EditBox(font, leftX, biomesUrlRowY, fullWidth, ROW_HEIGHT, BIOMES_BASE_URL_LABEL);
        biomesBaseUrlBox.setMaxLength(512);
        biomesBaseUrlBox.setValue(selectedBiomesBaseUrl);
        biomesBaseUrlBox.setResponder(ignored -> updateValidationState());
        addRenderableWidget(biomesBaseUrlBox);

        surfaceWaterBaseUrlBox = new EditBox(font, leftX, waterUrlRowY, fullWidth, ROW_HEIGHT, SURFACE_WATER_BASE_URL_LABEL);
        surfaceWaterBaseUrlBox.setMaxLength(512);
        surfaceWaterBaseUrlBox.setValue(selectedSurfaceWaterBaseUrl);
        surfaceWaterBaseUrlBox.setResponder(ignored -> updateValidationState());
        addRenderableWidget(surfaceWaterBaseUrlBox);

        terrainFixesButton = CycleButton.<String>builder(this::terrainFixesLabel, selectedTerrainFixes)
            .withValues(List.of(EarthGenerationProfile.TERRAIN_FIXES_NONE, EarthGenerationProfile.TERRAIN_FIXES_ISOLATED_COLUMNS))
            .create(leftX, terrainFixesRowY, fullWidth, ROW_HEIGHT, TERRAIN_FIXES_LABEL, (button, value) -> selectedTerrainFixes = value);
        terrainFixesButton.setTooltip(Tooltip.create(
            Component.translatable("terrarium_expanded.customize.earth.terrain_fixes.tooltip")
        ));
        addRenderableWidget(terrainFixesButton);

        cavesButton = createToggleButton(leftX, toggleRow1Y, halfWidth, CAVES_LABEL, selectedCaves, value -> selectedCaves = value);
        villagesButton = createToggleButton(rightX, toggleRow1Y, halfWidth, VILLAGES_LABEL, selectedVillages, value -> selectedVillages = value);
        canyonsButton = createToggleButton(leftX, toggleRow2Y, halfWidth, CANYONS_LABEL, selectedCanyons, value -> selectedCanyons = value);
        aquifersButton = CycleButton.<EarthAquiferMode>builder(this::aquiferModeLabel, selectedAquiferMode)
            .withValues(List.of(EarthAquiferMode.values()))
            .create(rightX, toggleRow2Y, halfWidth, ROW_HEIGHT, CAVE_FLUIDS_LABEL, (button, value) -> {
                selectedAquiferMode = value;
                updateValidationState();
            });
        aquifersButton.setValue(selectedAquiferMode);
        extraUndergroundButton = createToggleButton(
            leftX,
            toggleRow3Y,
            halfWidth,
            EXTRA_UNDERGROUND_LABEL,
            selectedExtraUnderground,
            value -> selectedExtraUnderground = value
        );
        worldBorderButton = createToggleButton(
            rightX,
            toggleRow3Y,
            halfWidth,
            WORLD_BORDER_LABEL,
            selectedWorldBorder,
            value -> selectedWorldBorder = value
        );
        waterSuppressionButton = createToggleButton(
            leftX,
            toggleRow4Y,
            halfWidth,
            WATER_SUPPRESSION_LABEL,
            selectedInlandWater.waterSuppression(),
            value -> selectedInlandWater = new InlandWaterSettings(
                selectedInlandWater.enabled(), selectedInlandWater.minWaterMonths(), value, selectedInlandWater.waterInfill()
            )
        );
        waterSuppressionButton.setTooltip(Tooltip.create(
            Component.translatable("terrarium_expanded.customize.earth.water_suppression.tooltip")
        ));
        waterInfillButton = createToggleButton(
            rightX,
            toggleRow4Y,
            halfWidth,
            WATER_INFILL_LABEL,
            selectedInlandWater.waterInfill(),
            value -> selectedInlandWater = new InlandWaterSettings(
                selectedInlandWater.enabled(), selectedInlandWater.minWaterMonths(), selectedInlandWater.waterSuppression(), value
            )
        );
        waterInfillButton.setTooltip(Tooltip.create(
            Component.translatable("terrarium_expanded.customize.earth.water_infill.tooltip")
        ));
        addRenderableWidget(cavesButton);
        addRenderableWidget(villagesButton);
        addRenderableWidget(canyonsButton);
        addRenderableWidget(aquifersButton);
        addRenderableWidget(extraUndergroundButton);
        addRenderableWidget(worldBorderButton);
        addRenderableWidget(waterSuppressionButton);
        addRenderableWidget(waterInfillButton);

        doneButton = addRenderableWidget(
            Button.builder(CommonComponents.GUI_DONE, button -> applyAndClose())
                .bounds(width / 2 - 102, buttonY, 100, 20)
                .build()
        );
        addRenderableWidget(
            Button.builder(CommonComponents.GUI_CANCEL, button -> onClose())
                .bounds(width / 2 + 2, buttonY, 100, 20)
                .build()
        );

        scrollOffset = 0;
        draggingScrollbar = false;
        updateScrollLimits();
        refreshScrollableWidgetPositions();
        updateValidationState();
    }

    private void layoutScreen() {
        int horizontalPadding = 80;
        fullWidth = Math.min(560, Math.max(320, width - horizontalPadding));
        int gutter = 8;
        halfWidth = (fullWidth - gutter) / 2;
        leftX = (width - fullWidth) / 2;
        rightX = leftX + halfWidth + gutter;
        scrollbarX = leftX + fullWidth + 8;

        titleY = 14;
        contentTop = titleY + 22;
        buttonY = height - 28;
        viewportTop = contentTop;
        viewportBottom = buttonY - 8;

        int y = contentTop;
        zoomRowY = y;
        y += ROW_HEIGHT + ROW_GAP;
        biomeIntegrationLabelY = y;
        y += LABEL_GAP;
        biomeIntegrationRowY = y;
        y += ROW_HEIGHT + SECTION_GAP;
        worldSizeInfoY = y;
        y += 10;
        scaleInfoY = y;
        y += SECTION_GAP;
        heightValidationY = y;
        if (validationKind == ValidationKind.HEIGHT && validationMessage != null) {
            y += heightValidationBlockHeight(validationMessage) + ROW_GAP;
        }
        shapeLabelY = y;
        y += LABEL_GAP;
        shapeRowY = y;
        y += ROW_HEIGHT + SECTION_GAP;
        seaLevelLabelY = y;
        y += LABEL_GAP;
        seaLevelRowY = y;
        y += ROW_HEIGHT + ROW_GAP;
        seaLevelInfoY = y;
        y += 10 + SECTION_GAP;
        heightModeLabelY = y;
        y += LABEL_GAP;
        heightModeRowY = y;
        y += ROW_HEIGHT + SECTION_GAP;
        spawnLabelY = y;
        y += LABEL_GAP;
        spawnRowY = y;
        y += ROW_HEIGHT + SECTION_GAP;
        terrainUrlLabelY = y;
        y += LABEL_GAP;
        terrainUrlRowY = y;
        y += ROW_HEIGHT + ROW_GAP;
        biomesUrlLabelY = y;
        y += LABEL_GAP;
        biomesUrlRowY = y;
        y += ROW_HEIGHT + ROW_GAP;
        waterUrlLabelY = y;
        y += LABEL_GAP;
        waterUrlRowY = y;
        y += ROW_HEIGHT + SECTION_GAP;
        terrainFixesLabelY = y;
        y += LABEL_GAP;
        terrainFixesRowY = y;
        y += ROW_HEIGHT + SECTION_GAP;
        togglesHeaderY = y;
        y += LABEL_GAP;
        toggleRow1Y = y;
        y += ROW_HEIGHT + ROW_GAP;
        toggleRow2Y = y;
        y += ROW_HEIGHT + ROW_GAP;
        toggleRow3Y = y;
        y += ROW_HEIGHT + ROW_GAP;
        toggleRow4Y = y;
        contentHeight = (toggleRow4Y + ROW_HEIGHT) - contentTop;
    }

    private void updateScrollLimits() {
        int viewportHeight = Math.max(1, viewportBottom - viewportTop);
        maxScroll = Math.max(0, contentHeight - viewportHeight);
        scrollOffset = clamp(scrollOffset, 0, maxScroll);
    }

    private void refreshScrollableWidgetPositions() {
        refreshWidget(zoomButton, zoomRowY);
        refreshWidget(biomeIntegrationButton, biomeIntegrationRowY);
        refreshWidget(maxMountainYBox, shapeRowY);
        refreshWidget(oceanFloorYBox, shapeRowY);
        refreshWidget(seaLevelSlider, seaLevelRowY);
        refreshWidget(belowSeaHeightModeButton, heightModeRowY);
        refreshWidget(aboveSeaHeightModeButton, heightModeRowY);
        refreshWidget(spawnLatitudeBox, spawnRowY);
        refreshWidget(spawnLongitudeBox, spawnRowY);
        refreshWidget(terrainBaseUrlBox, terrainUrlRowY);
        refreshWidget(biomesBaseUrlBox, biomesUrlRowY);
        refreshWidget(surfaceWaterBaseUrlBox, waterUrlRowY);
        refreshWidget(terrainFixesButton, terrainFixesRowY);
        refreshWidget(cavesButton, toggleRow1Y);
        refreshWidget(villagesButton, toggleRow1Y);
        refreshWidget(canyonsButton, toggleRow2Y);
        refreshWidget(aquifersButton, toggleRow2Y);
        refreshWidget(extraUndergroundButton, toggleRow3Y);
        refreshWidget(worldBorderButton, toggleRow3Y);
        refreshWidget(waterSuppressionButton, toggleRow4Y);
        refreshWidget(waterInfillButton, toggleRow4Y);
    }

    private void refreshWidget(AbstractWidget widget, int baseY) {
        if (widget == null) {
            return;
        }
        int y = scrolledY(baseY);
        widget.setY(y);
        boolean visible = y + ROW_HEIGHT >= viewportTop && y <= viewportBottom;
        widget.visible = visible;
        widget.active = visible;
    }

    private int scrolledY(int baseY) {
        return baseY - scrollOffset;
    }

    private CycleButton<Boolean> createToggleButton(
        int x,
        int y,
        int width,
        Component label,
        boolean initialValue,
        java.util.function.Consumer<Boolean> onUpdate
    ) {
        CycleButton<Boolean> button = CycleButton.<Boolean>builder(this::booleanValueLabel, Boolean.valueOf(initialValue))
            .withValues(List.of(Boolean.TRUE, Boolean.FALSE))
            .create(x, y, width, ROW_HEIGHT, label, (cycle, value) -> {
                onUpdate.accept(value);
                updateValidationState();
            });
        button.setValue(Boolean.valueOf(initialValue));
        return button;
    }

    private Component booleanValueLabel(Boolean value) {
        return value.booleanValue()
            ? Component.translatable("options.on")
            : Component.translatable("options.off");
    }

    private Component terrainFixesLabel(String value) {
        return Component.translatable(EarthGenerationProfile.TERRAIN_FIXES_ISOLATED_COLUMNS.equals(value)
            ? "terrarium_expanded.customize.earth.terrain_fixes.isolated_columns"
            : "terrarium_expanded.customize.earth.terrain_fixes.none");
    }

    private Component aquiferModeLabel(EarthAquiferMode mode) {
        return Component.translatable(
            "terrarium_expanded.customize.earth.aquifer_mode." + mode.serializedName()
        );
    }

    private Component heightModeLabel(TerrainHeightMode mode) {
        return Component.translatable("terrarium_expanded.customize.earth.height_mode." + mode.getSerializedName());
    }

    private void updateValidationState() {
        ValidationKind previousKind = validationKind;
        int previousHeightValidationPixels = heightValidationBlockHeight(validationMessage);

        OptionalInt parsedMaxMountainY = parseMaxMountainY(maxMountainYBox.getValue());
        OptionalInt parsedOceanFloorY = parseOceanFloorY(oceanFloorYBox.getValue(), parsedMaxMountainY);
        OptionalDouble parsedSpawnLatitude = parseSpawnLatitude(spawnLatitudeBox.getValue());
        OptionalDouble parsedSpawnLongitude = parseSpawnLongitude(spawnLongitudeBox.getValue());
        if (parsedMaxMountainY.isEmpty() || parsedOceanFloorY.isEmpty() || parsedOceanFloorY.getAsInt() + 1 >= parsedMaxMountainY.getAsInt()) {
            doneButton.active = false;
            validationMessage = invalidHeightInput();
            validationKind = ValidationKind.HEIGHT;
            reflowLayoutIfNeeded(previousKind, previousHeightValidationPixels);
            return;
        }
        if (parsedSpawnLatitude.isEmpty() || parsedSpawnLongitude.isEmpty()) {
            doneButton.active = false;
            validationMessage = INVALID_GEO_INPUT;
            validationKind = ValidationKind.GEO;
            reflowLayoutIfNeeded(previousKind, previousHeightValidationPixels);
            return;
        }

        selectedMaxMountainY = parsedMaxMountainY.getAsInt();
        selectedOceanFloorY = parsedOceanFloorY.getAsInt();
        selectedSeaLevel = clamp(selectedSeaLevel, selectedOceanFloorY + 1, selectedMaxMountainY - 1);
        if (seaLevelSlider != null) {
            seaLevelSlider.setRange(selectedOceanFloorY + 1, selectedMaxMountainY - 1);
            seaLevelSlider.setSeaLevel(selectedSeaLevel);
        }
        selectedSpawnLatitude = parsedSpawnLatitude.getAsDouble();
        selectedSpawnLongitude = parsedSpawnLongitude.getAsDouble();
        selectedTerrainBaseUrl = terrainBaseUrlBox.getValue();
        selectedBiomesBaseUrl = biomesBaseUrlBox.getValue();
        selectedSurfaceWaterBaseUrl = surfaceWaterBaseUrlBox.getValue();
        try {
            new EarthGenerationProfile(
                selectedZoom,
                selectedMaxMountainY,
                selectedOceanFloorY,
                selectedSeaLevel,
                selectedBelowSeaHeightMode,
                selectedAboveSeaHeightMode,
                selectedTerrainBaseUrl,
                selectedBiomesBaseUrl,
                selectedSurfaceWaterBaseUrl,
                selectedTerrainFixes,
                selectedWorldgenToggles(),
                selectedWorldBorder,
                selectedSpawnLatitude,
                selectedSpawnLongitude,
                selectedInlandWater
            );
            doneButton.active = true;
            validationMessage = null;
            validationKind = ValidationKind.NONE;
        } catch (IllegalArgumentException exception) {
            doneButton.active = false;
            validationMessage = INVALID_URL_INPUT;
            validationKind = ValidationKind.URL;
        }
        reflowLayoutIfNeeded(previousKind, previousHeightValidationPixels);
    }

    private void applyAndClose() {
        updateValidationState();
        if (!doneButton.active) {
            return;
        }

        parent.getUiState().updateDimensions((registryAccess, worldDimensions) -> {
            var currentGenerator = worldDimensions.overworld();
            if (!(currentGenerator instanceof NoiseBasedChunkGenerator noiseBased)) {
                return worldDimensions;
            }

            BiomeSource currentBiomeSource = noiseBased.getBiomeSource();
            if (!(currentBiomeSource instanceof EcoregionBiomeSource)) {
                return worldDimensions;
            }

            var biomeLookup = registryAccess.lookupOrThrow(Registries.BIOME);
            var biomeSourceParameterListLookup = registryAccess.lookupOrThrow(Registries.MULTI_NOISE_BIOME_SOURCE_PARAMETER_LIST);
            EcoregionBiomeSource updatedBiomeSource = new EcoregionBiomeSource(
                biomeLookup,
                biomeSourceParameterListLookup,
                new EarthGenerationProfile(
                    selectedZoom,
                    selectedMaxMountainY,
                    selectedOceanFloorY,
                    selectedSeaLevel,
                    selectedBelowSeaHeightMode,
                    selectedAboveSeaHeightMode,
                    selectedTerrainBaseUrl,
                    selectedBiomesBaseUrl,
                    selectedSurfaceWaterBaseUrl,
                    selectedTerrainFixes,
                    selectedWorldgenToggles(),
                    selectedWorldBorder,
                    selectedSpawnLatitude,
                    selectedSpawnLongitude,
                    selectedInlandWater
                ),
                selectedBiomeIntegration
            );
            NoiseBasedChunkGenerator updatedGenerator = new NoiseBasedChunkGenerator(updatedBiomeSource, noiseBased.generatorSettings());
            return worldDimensions.replaceOverworldGenerator(registryAccess, updatedGenerator);
        });
        onClose();
    }

    @Override
    public boolean mouseScrolled(double mouseX, double mouseY, double scrollX, double scrollY) {
        if (maxScroll > 0) {
            int delta = (int) Math.round(-scrollY * 18.0);
            if (delta != 0) {
                setScrollOffset(scrollOffset + delta);
                return true;
            }
        }
        return super.mouseScrolled(mouseX, mouseY, scrollX, scrollY);
    }

    @Override
    public boolean mouseClicked(MouseButtonEvent event, boolean bl) {
        if (event.button() == 0 && isOverScrollbar(event.x(), event.y())) {
            draggingScrollbar = true;
            updateScrollFromMouseY(event.y());
            return true;
        }
        return super.mouseClicked(event, bl);
    }

    @Override
    public boolean mouseDragged(MouseButtonEvent event, double dragX, double dragY) {
        if (draggingScrollbar && event.button() == 0) {
            updateScrollFromMouseY(event.y());
            return true;
        }
        return super.mouseDragged(event, dragX, dragY);
    }

    @Override
    public boolean mouseReleased(MouseButtonEvent event) {
        if (draggingScrollbar && event.button() == 0) {
            draggingScrollbar = false;
            return true;
        }
        return super.mouseReleased(event);
    }

    private void setScrollOffset(int newOffset) {
        int clamped = clamp(newOffset, 0, maxScroll);
        if (clamped == scrollOffset) {
            return;
        }
        scrollOffset = clamped;
        refreshScrollableWidgetPositions();
    }

    private boolean isOverScrollbar(double mouseX, double mouseY) {
        if (maxScroll <= 0) {
            return false;
        }
        int barWidth = 6;
        return mouseX >= scrollbarX
            && mouseX < scrollbarX + barWidth
            && mouseY >= viewportTop
            && mouseY <= viewportBottom;
    }

    private void updateScrollFromMouseY(double mouseY) {
        if (maxScroll <= 0) {
            return;
        }
        int trackHeight = Math.max(1, viewportBottom - viewportTop);
        int thumbHeight = thumbHeight(trackHeight);
        int travel = Math.max(1, trackHeight - thumbHeight);
        double centered = mouseY - viewportTop - (thumbHeight / 2.0);
        double normalized = centered / (double) travel;
        normalized = Math.max(0.0, Math.min(1.0, normalized));
        setScrollOffset((int) Math.round(normalized * maxScroll));
    }

    @Override
    public void onClose() {
        if (minecraft != null) {
            minecraft.setScreen(parent);
        }
    }

    @Override
    public void render(GuiGraphics guiGraphics, int mouseX, int mouseY, float partialTick) {
        // 1.21.11 enforces at most one blur pass per frame. Using a plain dim fill
        // avoids double-blur crashes when the parent screen already requested blur.
        guiGraphics.fill(0, 0, width, height, 0xA0101010);

        int centerX = width / 2;
        int span = EarthGenConfig.blockSpanForZoom(selectedZoom);
        double metersPerBlock = EarthGenConfig.metersPerBlockForZoom(selectedZoom);

        guiGraphics.drawCenteredString(font, TITLE, centerX, titleY, withOpaqueAlpha(0xFFFFFF));

        drawLabelIfVisible(guiGraphics, BIOME_INTEGRATION_LABEL, leftX, biomeIntegrationLabelY, 0xCFCFCF);
        drawLabelIfVisible(guiGraphics, MAX_MOUNTAIN_LABEL, leftX, shapeLabelY, 0xCFCFCF);
        drawLabelIfVisible(guiGraphics, OCEAN_DEPTH_LABEL, rightX, shapeLabelY, 0xCFCFCF);
        drawLabelIfVisible(guiGraphics, SEA_LEVEL_LABEL, leftX, seaLevelLabelY, 0xCFCFCF);
        drawLabelIfVisible(guiGraphics, belowSeaVerticalScaleLabel(), leftX, seaLevelInfoY, 0xAFAFAF);
        drawLabelIfVisible(guiGraphics, aboveSeaVerticalScaleLabel(), rightX, seaLevelInfoY, 0xAFAFAF);
        drawLabelIfVisible(guiGraphics, BELOW_SEA_HEIGHT_MODE_LABEL, leftX, heightModeLabelY, 0xCFCFCF);
        drawLabelIfVisible(guiGraphics, ABOVE_SEA_HEIGHT_MODE_LABEL, rightX, heightModeLabelY, 0xCFCFCF);
        drawLabelIfVisible(guiGraphics, SPAWN_LATITUDE_LABEL, leftX, spawnLabelY, 0xCFCFCF);
        drawLabelIfVisible(guiGraphics, SPAWN_LONGITUDE_LABEL, rightX, spawnLabelY, 0xCFCFCF);
        drawLabelIfVisible(guiGraphics, TERRAIN_BASE_URL_LABEL, leftX, terrainUrlLabelY, 0xCFCFCF);
        drawLabelIfVisible(guiGraphics, BIOMES_BASE_URL_LABEL, leftX, biomesUrlLabelY, 0xCFCFCF);
        drawLabelIfVisible(guiGraphics, SURFACE_WATER_BASE_URL_LABEL, leftX, waterUrlLabelY, 0xCFCFCF);
        drawLabelIfVisible(guiGraphics, TERRAIN_FIXES_LABEL, leftX, terrainFixesLabelY, 0xCFCFCF);
        drawCenteredIfVisible(
            guiGraphics,
            TOGGLES_HEADER,
            centerX,
            togglesHeaderY,
            0xCFCFCF
        );
        drawCenteredIfVisible(
            guiGraphics,
            Component.translatable("terrarium_expanded.customize.earth.world_size", span, span),
            centerX,
            worldSizeInfoY,
            0xAFAFAF
        );
        drawCenteredIfVisible(
            guiGraphics,
            Component.translatable("terrarium_expanded.customize.earth.block_ratio", formatDistanceLabel(metersPerBlock)),
            centerX,
            scaleInfoY,
            0xAFAFAF
        );
        Component biomeProviderStatus = biomeProviderStatusLabel();
        if (biomeProviderStatus != null) {
            int color = selectedProviderMissing() ? 0xFFAA4D : 0xAFAFAF;
            drawLabelIfVisible(guiGraphics, biomeProviderStatus, rightX, biomeIntegrationRowY + 6, color);
        }

        renderScrollbar(guiGraphics);

        // Render widgets after static labels so controls appear on top.
        super.render(guiGraphics, mouseX, mouseY, partialTick);

        if (validationMessage != null) {
            if (validationKind == ValidationKind.HEIGHT) {
                renderHeightValidation(guiGraphics, validationMessage);
            } else {
                renderFooterValidation(guiGraphics, validationMessage, centerX);
            }
        }
    }

    private void renderHeightValidation(GuiGraphics guiGraphics, Component message) {
        List<FormattedCharSequence> lines = font.split(message, fullWidth);
        int lineHeight = font.lineHeight + 1;
        int startY = scrolledY(heightValidationY);
        for (int i = 0; i < lines.size(); i++) {
            int lineY = startY + i * lineHeight;
            if (lineY >= viewportTop - 10 && lineY <= viewportBottom) {
                guiGraphics.drawString(font, lines.get(i), leftX, lineY, withOpaqueAlpha(0xFF6B6B));
            }
        }
    }

    private void renderFooterValidation(GuiGraphics guiGraphics, Component message, int centerX) {
        List<FormattedCharSequence> lines = font.split(message, fullWidth);
        int lineHeight = font.lineHeight + 1;
        int totalHeight = lines.size() * lineHeight;
        int startY = buttonY - totalHeight - 3;
        for (int i = 0; i < lines.size(); i++) {
            guiGraphics.drawCenteredString(font, lines.get(i), centerX, startY + i * lineHeight, withOpaqueAlpha(0xFF6B6B));
        }
    }

    private void drawLabelIfVisible(GuiGraphics guiGraphics, Component text, int x, int baseY, int color) {
        int y = scrolledY(baseY);
        if (y >= viewportTop - 10 && y <= viewportBottom) {
            guiGraphics.drawString(font, text, x, y, withOpaqueAlpha(color));
        }
    }

    private void drawCenteredIfVisible(GuiGraphics guiGraphics, Component text, int centerX, int baseY, int color) {
        int y = scrolledY(baseY);
        if (y >= viewportTop - 10 && y <= viewportBottom) {
            guiGraphics.drawCenteredString(font, text, centerX, y, withOpaqueAlpha(color));
        }
    }

    private static int withOpaqueAlpha(int rgbOrArgb) {
        return rgbOrArgb | 0xFF000000;
    }

    private void renderScrollbar(GuiGraphics guiGraphics) {
        if (maxScroll <= 0) {
            return;
        }
        int barWidth = 6;
        int trackHeight = Math.max(1, viewportBottom - viewportTop);
        int thumbHeight = thumbHeight(trackHeight);
        int travel = Math.max(1, trackHeight - thumbHeight);
        int thumbY = viewportTop + (int) Math.round((scrollOffset / (double) maxScroll) * travel);
        guiGraphics.fill(scrollbarX, viewportTop, scrollbarX + barWidth, viewportBottom, 0x66000000);
        int thumbColor = draggingScrollbar ? 0xFFE0E0E0 : 0xFFC0C0C0;
        guiGraphics.fill(scrollbarX, thumbY, scrollbarX + barWidth, thumbY + thumbHeight, thumbColor);
    }

    private int thumbHeight(int trackHeight) {
        int viewportHeight = Math.max(1, viewportBottom - viewportTop);
        int thumb = (int) Math.round((viewportHeight / (double) (viewportHeight + maxScroll)) * trackHeight);
        return clamp(thumb, 24, trackHeight);
    }

    private EarthWorldgenToggles selectedWorldgenToggles() {
        return new EarthWorldgenToggles(
            selectedCaves,
            selectedCanyons,
            selectedExtraUnderground,
            selectedAquiferMode.aquifersEnabled(),
            selectedAquiferMode.lavaAquifersEnabled(),
            selectedVillages
        );
    }

    private OptionalInt parseMaxMountainY(String raw) {
        if (raw == null || raw.isBlank()) {
            return OptionalInt.empty();
        }
        try {
            int y = Integer.parseInt(raw.trim());
            if (y < EarthGenConfig.MIN_SEA_LEVEL + 1 || y > maxTerrainYLimit) {
                return OptionalInt.empty();
            }
            return OptionalInt.of(y);
        } catch (IllegalArgumentException ignored) {
            return OptionalInt.empty();
        }
    }

    private Component invalidHeightInput() {
        return Component.translatable(
            "terrarium_expanded.customize.earth.invalid_height_input",
            EarthGenConfig.MIN_SEA_LEVEL + 1,
            maxTerrainYLimit,
            EarthGenConfig.MIN_TERRAIN_Y,
            maxTerrainYLimit - 2,
            EarthGenConfig.MIN_SEA_LEVEL,
            maxTerrainYLimit - 1
        );
    }

    private static OptionalInt parseOceanFloorY(String raw, OptionalInt parsedMaxMountainY) {
        if (raw == null || raw.isBlank()) {
            return OptionalInt.empty();
        }
        try {
            int y = Integer.parseInt(raw.trim());
            int maxOceanFloorY = parsedMaxMountainY.isPresent()
                ? parsedMaxMountainY.getAsInt() - 2
                : EarthGenConfig.MAX_OCEAN_FLOOR_Y;
            if (y < EarthGenConfig.MIN_TERRAIN_Y || y > maxOceanFloorY) {
                return OptionalInt.empty();
            }
            return OptionalInt.of(y);
        } catch (IllegalArgumentException ignored) {
            return OptionalInt.empty();
        }
    }

    private static OptionalDouble parseSpawnLatitude(String raw) {
        if (raw == null || raw.isBlank()) {
            return OptionalDouble.empty();
        }
        try {
            double latitude = Double.parseDouble(raw.trim());
            if (!Double.isFinite(latitude)) {
                return OptionalDouble.empty();
            }
            if (latitude < -EarthGenConfig.MAX_MERCATOR_LATITUDE || latitude > EarthGenConfig.MAX_MERCATOR_LATITUDE) {
                return OptionalDouble.empty();
            }
            return OptionalDouble.of(latitude);
        } catch (IllegalArgumentException ignored) {
            return OptionalDouble.empty();
        }
    }

    private static OptionalDouble parseSpawnLongitude(String raw) {
        if (raw == null || raw.isBlank()) {
            return OptionalDouble.empty();
        }
        try {
            double longitude = Double.parseDouble(raw.trim());
            if (!Double.isFinite(longitude)) {
                return OptionalDouble.empty();
            }
            if (longitude < EarthGenConfig.MIN_LONGITUDE || longitude > EarthGenConfig.MAX_LONGITUDE) {
                return OptionalDouble.empty();
            }
            return OptionalDouble.of(longitude);
        } catch (IllegalArgumentException ignored) {
            return OptionalDouble.empty();
        }
    }

    private static String formatDistanceLabel(double metersPerBlock) {
        if (metersPerBlock >= 1000.0) {
            return String.format(Locale.ROOT, "%.3f km", metersPerBlock / 1000.0);
        }
        return String.format(Locale.ROOT, "%.2f m", metersPerBlock);
    }

    private Component belowSeaVerticalScaleLabel() {
        int belowBlocks = Math.max(1, (selectedSeaLevel - 1) - selectedOceanFloorY);
        return Component.translatable(
            "terrarium_expanded.customize.earth.vertical_scale_below",
            formatVerticalMetersPerY(EarthGenConfig.OCEAN_FLOOR_DEPTH_METERS / belowBlocks)
        );
    }

    private Component aboveSeaVerticalScaleLabel() {
        int aboveBlocks = Math.max(1, selectedMaxMountainY - (selectedSeaLevel - 1));
        return Component.translatable(
            "terrarium_expanded.customize.earth.vertical_scale_above",
            formatVerticalMetersPerY(EarthGenConfig.MAX_ABOVE_SEA_METERS / aboveBlocks)
        );
    }

    private static String formatVerticalMetersPerY(double metersPerY) {
        if (metersPerY >= 1000.0) {
            return String.format(Locale.ROOT, "%.2f km/Y", metersPerY / 1000.0);
        }
        return String.format(Locale.ROOT, "%.1f m/Y", metersPerY);
    }

    private static PresetSettings resolveCurrentSettings(WorldCreationContext context) {
        var currentGenerator = context.selectedDimensions().overworld();
        if (!(currentGenerator instanceof NoiseBasedChunkGenerator noiseBased)) {
            return PresetSettings.defaults();
        }
        int maxTerrainYLimit = resolveMaxTerrainYLimit(context, noiseBased);
        EarthGenConfig.setActiveMaxTerrainY(maxTerrainYLimit);
        BiomeSource currentBiomeSource = noiseBased.getBiomeSource();
        if (currentBiomeSource instanceof EcoregionBiomeSource ecoregionBiomeSource) {
            int clampedMaxMountainY = Math.min(ecoregionBiomeSource.maxMountainY(), maxTerrainYLimit);
            return new PresetSettings(
                ecoregionBiomeSource.zoom(),
                clampedMaxMountainY,
                ecoregionBiomeSource.oceanFloorY(),
                ecoregionBiomeSource.seaLevel(),
                ecoregionBiomeSource.belowSeaHeightMode(),
                ecoregionBiomeSource.aboveSeaHeightMode(),
                ecoregionBiomeSource.terrainBaseUrl(),
                ecoregionBiomeSource.biomesBaseUrl(),
                ecoregionBiomeSource.surfaceWaterBaseUrl(),
                ecoregionBiomeSource.terrainFixes(),
                ecoregionBiomeSource.worldBorder(),
                ecoregionBiomeSource.spawnLatitude(),
                ecoregionBiomeSource.spawnLongitude(),
                ecoregionBiomeSource.biomeIntegration(),
                ecoregionBiomeSource.worldgenToggles(),
                maxTerrainYLimit,
                ecoregionBiomeSource.generationProfile().inlandWater()
            );
        }
        return PresetSettings.defaults();
    }

    private static int resolveMaxTerrainYLimit(WorldCreationContext context, NoiseBasedChunkGenerator generator) {
        try {
            // Datapack dimension definitions override world preset dimensions at world creation time.
            // Prefer the datapack LevelStem registry for the most accurate build-height view in UI.
            Integer fromDatapack = maxTerrainYFromLevelStemRegistry(context.datapackDimensions());
            if (fromDatapack != null) {
                return fromDatapack.intValue();
            }

            Integer fromSelectedDimensions = context.selectedDimensions()
                .get(LevelStem.OVERWORLD)
                .map(EarthPresetEditorScreen::maxTerrainYFromLevelStem)
                .orElse(null);
            if (fromSelectedDimensions != null) {
                return fromSelectedDimensions.intValue();
            }

            return EarthGenConfig.maxTerrainYFromVerticalRange(
                generator.generatorSettings().value().noiseSettings().minY(),
                generator.generatorSettings().value().noiseSettings().height()
            );
        } catch (RuntimeException ignored) {
            return EarthGenConfig.DEFAULT_MAX_MOUNTAIN_Y;
        }
    }

    private static Integer maxTerrainYFromLevelStemRegistry(Registry<LevelStem> stems) {
        if (stems == null) {
            return null;
        }
        return stems.getOptional(LevelStem.OVERWORLD)
            .map(EarthPresetEditorScreen::maxTerrainYFromLevelStem)
            .orElse(null);
    }

    private static int maxTerrainYFromLevelStem(LevelStem stem) {
        DimensionType type = stem.type().value();
        return EarthGenConfig.maxTerrainYFromVerticalRange(type.minY(), type.height());
    }

    private static List<Integer> supportedZooms() {
        List<Integer> values = new ArrayList<>();
        for (int zoom = EarthGenConfig.MIN_ZOOM; zoom <= EarthGenConfig.MAX_ZOOM; zoom++) {
            values.add(zoom);
        }
        return List.copyOf(values);
    }

    private static int clamp(int value, int min, int max) {
        return Math.max(min, Math.min(max, value));
    }

    private Component biomeIntegrationModeLabel(BiomeIntegrationMode mode) {
        return switch (mode) {
            case AUTO -> Component.translatable("terrarium_expanded.customize.earth.biome_integration.auto");
            case VANILLA -> Component.translatable("terrarium_expanded.customize.earth.biome_integration.vanilla");
            case BIOMES_O_PLENTY -> Component.translatable("terrarium_expanded.customize.earth.biome_integration.biomes_o_plenty");
            case REGIONS_UNEXPLORED -> Component.translatable("terrarium_expanded.customize.earth.biome_integration.regions_unexplored");
            case NATURES_SPIRIT -> Component.translatable("terrarium_expanded.customize.earth.biome_integration.natures_spirit");
        };
    }

    private Component biomeProviderStatusLabel() {
        return switch (selectedBiomeIntegration) {
            case BIOMES_O_PLENTY -> biomesOPlentyLoaded
                ? Component.literal("Biomes O' Plenty detected: " + biomesOPlentyVersion)
                : BIOMES_O_PLENTY_MISSING_WARNING;
            case REGIONS_UNEXPLORED -> regionsUnexploredLoaded
                ? Component.literal("Regions Unexplored detected: " + regionsUnexploredVersion)
                : REGIONS_UNEXPLORED_MISSING_WARNING;
            case NATURES_SPIRIT -> naturesSpiritLoaded
                ? Component.literal("Nature's Spirit detected: " + naturesSpiritVersion)
                : NATURES_SPIRIT_MISSING_WARNING;
            case AUTO -> autoBiomeProviderStatusLabel();
            case VANILLA -> null;
        };
    }

    private Component autoBiomeProviderStatusLabel() {
        List<String> detected = new ArrayList<>();
        if (biomesOPlentyLoaded) {
            detected.add("Biomes O' Plenty " + biomesOPlentyVersion);
        }
        if (regionsUnexploredLoaded) {
            detected.add("Regions Unexplored " + regionsUnexploredVersion);
        }
        if (naturesSpiritLoaded) {
            detected.add("Nature's Spirit " + naturesSpiritVersion);
        }
        if (detected.isEmpty()) {
            return Component.literal("Auto: vanilla biomes");
        }
        return Component.literal("Auto: " + String.join(", ", detected));
    }

    private boolean selectedProviderMissing() {
        return (selectedBiomeIntegration == BiomeIntegrationMode.BIOMES_O_PLENTY && !biomesOPlentyLoaded)
            || (selectedBiomeIntegration == BiomeIntegrationMode.REGIONS_UNEXPLORED && !regionsUnexploredLoaded)
            || (selectedBiomeIntegration == BiomeIntegrationMode.NATURES_SPIRIT && !naturesSpiritLoaded);
    }

    private static boolean isModLoadedSafely(String modId) {
        try {
            return Platform.isModLoaded(modId);
        } catch (RuntimeException | LinkageError exception) {
            return false;
        }
    }

    private static String modVersionSafely(String modId) {
        try {
            return Platform.getOptionalMod(modId).map(dev.architectury.platform.Mod::getVersion).orElse("<unknown>");
        } catch (RuntimeException | LinkageError exception) {
            return "<unknown>";
        }
    }

    private int heightValidationBlockHeight(Component message) {
        if (message == null || font == null) {
            return 0;
        }
        int lineHeight = font.lineHeight + 1;
        return font.split(message, fullWidth).size() * lineHeight;
    }

    private void reflowLayoutIfNeeded(ValidationKind previousKind, int previousHeightValidationPixels) {
        int currentHeightValidationPixels = heightValidationBlockHeight(validationMessage);
        boolean heightBlockWasVisible = previousKind == ValidationKind.HEIGHT && previousHeightValidationPixels > 0;
        boolean heightBlockIsVisible = validationKind == ValidationKind.HEIGHT && currentHeightValidationPixels > 0;
        boolean heightBlockSizeChanged = previousHeightValidationPixels != currentHeightValidationPixels;
        if (!heightBlockWasVisible && !heightBlockIsVisible && !heightBlockSizeChanged) {
            return;
        }
        layoutScreen();
        updateScrollLimits();
        refreshScrollableWidgetPositions();
    }

    private static final class SeaLevelSlider extends AbstractSliderButton {
        private int minSeaLevel;
        private int maxSeaLevel;
        private int seaLevel;
        private java.util.function.Consumer<Integer> updateListener = ignored -> {
        };

        private SeaLevelSlider(int x, int y, int width, int height, int minSeaLevel, int maxSeaLevel, int seaLevel) {
            super(x, y, width, height, Component.empty(), 0.0);
            this.minSeaLevel = minSeaLevel;
            this.maxSeaLevel = Math.max(minSeaLevel, maxSeaLevel);
            setSeaLevel(seaLevel);
        }

        private void setUpdateListener(java.util.function.Consumer<Integer> updateListener) {
            this.updateListener = updateListener == null ? ignored -> {
            } : updateListener;
        }

        private void setRange(int minSeaLevel, int maxSeaLevel) {
            this.minSeaLevel = minSeaLevel;
            this.maxSeaLevel = Math.max(minSeaLevel, maxSeaLevel);
            setSeaLevel(seaLevel);
        }

        private void setSeaLevel(int seaLevel) {
            this.seaLevel = clamp(seaLevel, minSeaLevel, maxSeaLevel);
            this.value = normalizedValue(this.seaLevel);
            updateMessage();
        }

        @Override
        protected void updateMessage() {
            setMessage(Component.translatable("terrarium_expanded.customize.earth.sea_level_value", seaLevel));
        }

        @Override
        protected void applyValue() {
            int resolvedSeaLevel = denormalizedValue(value);
            if (resolvedSeaLevel == seaLevel) {
                return;
            }
            seaLevel = resolvedSeaLevel;
            updateMessage();
            updateListener.accept(Integer.valueOf(seaLevel));
        }

        private double normalizedValue(int seaLevel) {
            int range = maxSeaLevel - minSeaLevel;
            if (range <= 0) {
                return 0.0;
            }
            return (seaLevel - minSeaLevel) / (double) range;
        }

        private int denormalizedValue(double value) {
            int range = maxSeaLevel - minSeaLevel;
            if (range <= 0) {
                return minSeaLevel;
            }
            return clamp(minSeaLevel + (int) Math.round(value * range), minSeaLevel, maxSeaLevel);
        }
    }

    private enum ValidationKind {
        NONE,
        HEIGHT,
        URL,
        GEO
    }

    private record PresetSettings(
        int zoom,
        int maxMountainY,
        int oceanFloorY,
        int seaLevel,
        TerrainHeightMode belowSeaHeightMode,
        TerrainHeightMode aboveSeaHeightMode,
        String terrainBaseUrl,
        String biomesBaseUrl,
        String surfaceWaterBaseUrl,
        String terrainFixes,
        boolean worldBorder,
        double spawnLatitude,
        double spawnLongitude,
        BiomeIntegrationMode biomeIntegration,
        EarthWorldgenToggles worldgenToggles,
        int maxTerrainYLimit,
        InlandWaterSettings inlandWater
    ) {
        private static final PresetSettings DEFAULT = new PresetSettings(
            EarthGenConfig.DEFAULT_ZOOM,
            EarthGenConfig.DEFAULT_MAX_MOUNTAIN_Y,
            EarthGenConfig.DEFAULT_OCEAN_FLOOR_Y,
            EarthGenConfig.DEFAULT_SEA_LEVEL,
            TerrainHeightMode.EVEN_SCALE,
            TerrainHeightMode.EVEN_SCALE,
            EarthGenerationProfile.DEFAULT_TERRAIN_BASE_URL,
            EarthGenerationProfile.DEFAULT_BIOMES_BASE_URL,
            EarthGenerationProfile.DEFAULT_SURFACE_WATER_BASE_URL,
            EarthGenerationProfile.DEFAULT_TERRAIN_FIXES,
            false,
            EarthGenerationProfile.DEFAULT_SPAWN_LATITUDE,
            EarthGenerationProfile.DEFAULT_SPAWN_LONGITUDE,
            BiomeIntegrationMode.AUTO,
            EarthWorldgenToggles.defaults(),
            EarthGenConfig.DEFAULT_MAX_MOUNTAIN_Y,
            InlandWaterSettings.DEFAULT
        );

        private static PresetSettings defaults() {
            return DEFAULT;
        }
    }
}
