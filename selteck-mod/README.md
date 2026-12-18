# Selteck 1.0.0

Minecraft 1.21.11 / Forge 61.2.5 / Java 21.

Client mod. Press **U** to open the interface. The key can be changed in Minecraft Controls.

Current implementation includes a dark Selteck screen, ordinary/enchantment filter tabs, purchase history, configurable delays, auction search command, visible container slot scanning, displayed-name matching, lore price parsing, minimum stack size, shulker exclusion and Shift-click purchase attempts.

Build with Java 21 and Gradle:
`gradle build`

The JAR is created in `build/libs/`.

Important: auction server implementations differ. Price parsing currently reads item lore lines containing a dollar amount. The refresh fallback reissues `/ah search <name>`. Successful purchase detection watches the clicked slot for disappearance/change. Enchantment and durability filters currently use literal tooltip/lore text matching and may need server-specific wording adjustments.
