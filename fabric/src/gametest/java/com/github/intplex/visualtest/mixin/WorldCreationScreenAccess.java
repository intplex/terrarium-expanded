package com.github.intplex.visualtest.mixin;

import com.mojang.datafixers.util.Pair;
import java.nio.file.Path;
import java.util.function.Consumer;
import net.minecraft.client.gui.screens.worldselection.CreateWorldScreen;
import net.minecraft.server.packs.repository.PackRepository;
import net.minecraft.world.level.WorldDataConfiguration;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.gen.Invoker;

/** Test-only access to the same selection/reload operation used by the player's pack screen. */
@Mixin(CreateWorldScreen.class)
public interface WorldCreationScreenAccess {
    @Invoker("getDataPackSelectionSettings")
    Pair<Path, PackRepository> terrarium$getPackSelection(WorldDataConfiguration configuration);

    @Invoker("applyNewPackConfig")
    void terrarium$applyPacks(PackRepository repository, WorldDataConfiguration configuration,
        Consumer<WorldDataConfiguration> onFailure);
}
