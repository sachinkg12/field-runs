package dev.fieldruns.toolsearch;

import java.util.ArrayList;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.function.Function;

/** Read-only tools backed by fictional equipment records and maintenance manuals. */
public final class Catalog {

    public record Entry(String name, String description, String kind, String inputSchema,
                        Function<Map<String, Object>, Map<String, Object>> lookup) {

        public Map<String, Object> execute(Map<String, Object> args) {
            return lookup.apply(args);
        }
    }

    public record Task(String id, String category, String question, String answer,
                       String source, String revision, List<String> requiredTools) {

        public Task {
            requiredTools = List.copyOf(requiredTools);
        }

        public Map<String, Object> arguments(int step) {
            return CASES.stream().filter(c -> c.task().id().equals(id)).findFirst()
                    .orElseThrow().arguments().get(step);
        }
    }

    private record Case(Task task, List<Map<String, Object>> arguments) { }

    private record Procedure(String name, String revision2, String revision4) {
        Map<String, String> byRevision() {
            return Map.of("R2", revision2, "R4", revision4);
        }
    }

    private record Equipment(String key, String terms, String assetId, String location,
                             String installedRevision, List<Procedure> procedures) { }

    private record Variant(String key, String title, String instruction) { }

    private record FacilityRecord(String key, String topic, String answer) { }

    private static final List<Equipment> EQUIPMENT = List.of(
            new Equipment("centrifugal_pump", "centrifugal pump or circulation pump", "CP-410-A", "Building A", "R4",
                    List.of(
                            new Procedure("inspection", "Record the seal-drain reading in the daily log.",
                                    "Record the sight-glass indicator and the seal-drain reading."),
                            new Procedure("maintenance", "Use the routine maintenance log for the pump assembly.",
                                    "Use the condition monitoring log for the pump assembly."),
                            new Procedure("troubleshooting", "Review the monthly vibration trend before opening a ticket.",
                                    "Review the baseline and most recent vibration readings before opening a ticket."),
                            new Procedure("service_bulletin", "The maintenance log now includes a seal-drain field.",
                                    "The inspection form now includes a sight-glass field."))),
            new Equipment("diaphragm_pump", "diaphragm pump or transfer pump", "DP-220-B", "Building B", "R2",
                    List.of(
                            new Procedure("inspection", "Record the cycle counter from the front display.",
                                    "Record the cycle counter and the last service date."),
                            new Procedure("maintenance", "Review the diaphragm service record during scheduled maintenance.",
                                    "Review the diaphragm service record and the spare assembly record."),
                            new Procedure("troubleshooting", "Record the displayed status code in the service ticket.",
                                    "Record the displayed status code and the cycle counter in the service ticket."),
                            new Procedure("service_bulletin", "The older service form remains available in the manual index.",
                                    "An updated spare assembly record replaces the earlier paper form."))),
            new Equipment("air_compressor", "air compressor or compressed air unit", "AC-120-C", "Building C", "R4",
                    List.of(
                            new Procedure("inspection", "Record the panel status in the compressor log.",
                                    "Record the panel status and the service indicator."),
                            new Procedure("maintenance", "Review the intake filter service date in the paper log.",
                                    "Review the intake filter service date in the service panel."),
                            new Procedure("troubleshooting", "Check the warning register in the compressor log.",
                                    "Check the inlet filter status on the service panel."),
                            new Procedure("service_bulletin", "The compressor log has a dedicated warning register.",
                                    "The service panel now reports the inlet filter status."))),
            new Equipment("air_handler", "air handler or ventilation unit", "AH-520-D", "Building D", "R4",
                    List.of(
                            new Procedure("inspection", "Record the filter indicator on the monthly checklist.",
                                    "Record the filter indicator and damper position on the inspection form."),
                            new Procedure("maintenance", "Review the fan maintenance record.",
                                    "Review the fan and damper maintenance records."),
                            new Procedure("troubleshooting", "Review the ventilation alarm log.",
                                    "Review the ventilation alarm log and the damper history."),
                            new Procedure("service_bulletin", "The monthly checklist includes the filter indicator.",
                                    "The inspection form adds a damper position field."))),
            new Equipment("belt_conveyor", "belt conveyor or transfer conveyor", "BC-615-E", "Building E", "R2",
                    List.of(
                            new Procedure("inspection", "Record the latest belt condition observation.",
                                    "Record the latest belt condition and roller observations."),
                            new Procedure("maintenance", "Review the belt tracking marks and log the reading.",
                                    "Review the belt tracking report and log the roller observation."),
                            new Procedure("troubleshooting", "Read the last belt status message in the service log.",
                                    "Read the last belt status and photo reference in the service log."),
                            new Procedure("service_bulletin", "The belt log records visible tracking marks.",
                                    "The updated belt log references the tracking report."))),
            new Equipment("plate_heat_exchanger", "plate heat exchanger or thermal recovery module", "HX-711-F", "Building F", "R2",
                    List.of(
                            new Procedure("inspection", "Record the inlet and outlet readings in the inspection log.",
                                    "Record the inlet and outlet readings and the inspection date."),
                            new Procedure("maintenance", "Review the latest plate pack service record.",
                                    "Review the plate pack service record and its supporting photographs."),
                            new Procedure("troubleshooting", "Compare the latest readings with the equipment log.",
                                    "Compare the latest readings with the commissioned baseline."),
                            new Procedure("service_bulletin", "The equipment log has a plate pack service section.",
                                    "The service record can now reference a photograph."))));

    private static final List<Variant> VARIANTS = List.of(
            new Variant("commissioning_inspection", "commissioning inspection checklist",
                    "Record the commissioning checklist reference and sign-off date."),
            new Variant("return_to_service_inspection", "return to service inspection checklist",
                    "Record the return to service checklist reference and verification date."),
            new Variant("archived_inspection", "archived inspection procedure",
                    "Record the condition indicator on the archived inspection form."),
            new Variant("training_inspection", "inspection training checklist",
                    "Record the training checklist reference in the demonstration log."),
            new Variant("vendor_inspection", "vendor inspection report",
                    "Record the vendor report reference and its issue date."),
            new Variant("warranty_inspection", "warranty inspection checklist",
                    "Record the warranty inspection form and the equipment serial reference."),
            new Variant("seasonal_inspection", "seasonal inspection checklist",
                    "Record the seasonal inspection form and the latest observation date."));

    private static final List<FacilityRecord> FACILITY_RECORDS = List.of(
            new FacilityRecord("get_meeting_room_capacity", "meeting room capacity", "The north meeting room seats 12."),
            new FacilityRecord("get_meeting_room_display", "meeting room display type", "The north meeting room has an HDMI display."),
            new FacilityRecord("get_meeting_room_layout", "meeting room furniture layout", "The north meeting room has a single conference table."),
            new FacilityRecord("get_meeting_room_hours", "meeting room opening hours", "The north meeting room opens at 8 a.m."),
            new FacilityRecord("get_meeting_room_accessibility", "meeting room accessibility information", "The north meeting room has a step-free entrance."),
            new FacilityRecord("get_meeting_room_booking_desk", "room booking desk", "The reception desk coordinates meeting room bookings."),
            new FacilityRecord("get_meeting_room_floor", "meeting room floor", "The north meeting room is on the second floor."),
            new FacilityRecord("get_mail_collection_time", "mail collection schedule", "Outgoing mail is collected at 3 p.m."),
            new FacilityRecord("get_mail_sorting_location", "mail sorting location", "Incoming mail is sorted in the west lobby."),
            new FacilityRecord("get_mail_envelope_sizes", "stocked envelope sizes", "The mail desk stocks A4 and A5 envelopes."),
            new FacilityRecord("get_mail_return_tray", "returned mail tray location", "The returned mail tray is beside the reception desk."),
            new FacilityRecord("get_mail_dispatch_days", "mail dispatch days", "Standard letters are dispatched on weekdays."),
            new FacilityRecord("get_mail_courier_point", "courier pickup point", "The courier pickup point is at the west entrance."),
            new FacilityRecord("get_mail_label_location", "mail label storage", "Address labels are in cabinet M2."),
            new FacilityRecord("get_library_opening_hours", "reference library hours", "The reference library opens at 9 a.m."),
            new FacilityRecord("get_library_return_slot", "reference library return slot", "The return slot is outside the reading room."),
            new FacilityRecord("get_library_reading_room_seats", "reading room seat count", "The reading room has 16 seats."),
            new FacilityRecord("get_library_borrowing_window", "reference library borrowing period", "Standard loans run for 14 days."),
            new FacilityRecord("get_library_public_catalog", "reference library catalog location", "The public catalog is on the reading room terminal."),
            new FacilityRecord("get_library_map_shelf", "map shelf location", "Campus maps are on shelf L5."),
            new FacilityRecord("get_library_periodical_shelf", "periodical shelf location", "Current periodicals are on shelf L2."),
            new FacilityRecord("get_cafe_breakfast_hours", "cafe breakfast hours", "The cafe serves breakfast from 8 to 10 a.m."),
            new FacilityRecord("get_cafe_lunch_hours", "cafe lunch hours", "The cafe serves lunch from noon to 2 p.m."),
            new FacilityRecord("get_cafe_seating_area", "cafe seating location", "Cafe seating is on the ground floor."),
            new FacilityRecord("get_cafe_reusable_cups", "reusable cup collection point", "Reusable cups are collected by the cafe exit."),
            new FacilityRecord("get_cafe_menu_board", "cafe menu board location", "The menu board is next to the cafe entrance."),
            new FacilityRecord("get_cafe_water_station", "cafe water station", "The water station is beside the ground floor seating area."),
            new FacilityRecord("get_cafe_outdoor_tables", "cafe outdoor seating", "The cafe has four outdoor tables."),
            new FacilityRecord("get_garden_path_map", "garden walking path map", "The garden path map is at the south gate."),
            new FacilityRecord("get_garden_bench_count", "garden bench count", "The west garden has six benches."),
            new FacilityRecord("get_garden_opening_hours", "garden opening hours", "The garden opens at 7 a.m."),
            new FacilityRecord("get_garden_seed_notice", "seed exchange schedule", "The seed exchange is on the first Friday of the month."),
            new FacilityRecord("get_garden_bird_list", "common garden bird list", "The garden record lists sparrows and robins."),
            new FacilityRecord("get_garden_map_board", "garden noticeboard location", "The garden noticeboard is beside the main path."),
            new FacilityRecord("get_garden_bed_count", "garden bed count", "The east garden has eight raised beds."));

    // These expected answers are authored separately from the tool lookup code.
    private static final List<Case> CASES = List.of(
            new Case(new Task("direct-compressor", "direct",
                    "What does revision R4 of the air compressor troubleshooting guide say to check? Cite the manual section.",
                    "Check the inlet filter status on the service panel.", "AC-120-C/R4/troubleshooting", "R4",
                    List.of("get_air_compressor_troubleshooting")), List.of(Map.of("revision", "R4"))),
            new Case(new Task("direct-conveyor", "direct",
                    "What step does the belt conveyor maintenance manual R2 give for recording belt tracking? Cite the manual section.",
                    "Review the belt tracking marks and log the reading.", "BC-615-E/R2/maintenance", "R2",
                    List.of("get_belt_conveyor_maintenance")), List.of(Map.of("revision", "R2"))),
            new Case(new Task("confusable-centrifugal", "confusable",
                    "The installed equipment is a centrifugal pump. What does its R2 inspection procedure say to record? Cite the manual section.",
                    "Record the seal-drain reading in the daily log.", "CP-410-A/R2/inspection", "R2",
                    List.of("get_centrifugal_pump_inspection")), List.of(Map.of("revision", "R2"))),
            new Case(new Task("confusable-diaphragm", "confusable",
                    "What does the diaphragm transfer pump inspection procedure specify for R4? Cite the manual section.",
                    "Record the cycle counter and the last service date.", "DP-220-B/R4/inspection", "R4",
                    List.of("get_diaphragm_pump_inspection")), List.of(Map.of("revision", "R4"))),
            new Case(new Task("chained-pump", "chained",
                    "Which inspection instruction applies to the circulation pump installed in Building A? Check the installation record and cite the procedure for that revision.",
                    "Record the sight-glass indicator and the seal-drain reading.", "CP-410-A/R4/inspection", "R4",
                    List.of("find_centrifugal_pump_inventory", "get_centrifugal_pump_inspection")),
                    List.of(Map.of("location", "Building A"), Map.of("revision", "R4"))),
            new Case(new Task("chained-air-handler", "chained",
                    "What is the inspection instruction for the ventilation unit fitted in Building D? Check the installed revision and cite the procedure for it.",
                    "Record the filter indicator and damper position on the inspection form.", "AH-520-D/R4/inspection", "R4",
                    List.of("find_air_handler_inventory", "get_air_handler_inspection")),
                    List.of(Map.of("location", "Building D"), Map.of("revision", "R4"))));

    private final List<Entry> entries;

    private Catalog(List<Entry> entries) {
        this.entries = List.copyOf(entries);
    }

    public static Catalog create(int size) {
        if (size != 30 && size != 100) {
            throw new IllegalArgumentException("Catalog size must be 30 or 100");
        }
        List<Entry> entries = new ArrayList<>();
        for (Equipment equipment : EQUIPMENT) {
            entries.add(inventory(equipment));
            for (Procedure procedure : equipment.procedures()) {
                entries.add(manual(equipment, procedure.name(), procedure.name().replace('_', ' '),
                        "core", procedure.byRevision()));
            }
        }
        if (size == 100) {
            for (Equipment equipment : EQUIPMENT.subList(0, 5)) {
                for (Variant variant : VARIANTS) {
                    entries.add(manual(equipment, variant.key(), variant.title(), "near-duplicate",
                            Map.of("R2", variant.instruction(), "R4", variant.instruction())));
                }
            }
            for (FacilityRecord record : FACILITY_RECORDS) {
                entries.add(facility(record));
            }
        }
        return new Catalog(entries);
    }

    public List<Entry> entries() {
        return entries;
    }

    public static List<Task> tasks() {
        return CASES.stream().map(Case::task).toList();
    }

    private static Entry inventory(Equipment equipment) {
        return new Entry("find_" + equipment.key() + "_inventory",
                "Look up the installed " + equipment.terms() + " in asset inventory by building. "
                        + "Returns the equipment identity and installed revision.",
                "core", schema("location", "Building name from the request"), args -> {
                    String location = argument(args, "location");
                    if (!equipment.location().equalsIgnoreCase(location)) {
                        return missing("No matching installed asset at that location");
                    }
                    return Map.of("ok", true, "equipmentFamily", equipment.key(), "assetId", equipment.assetId(),
                            "revision", equipment.installedRevision(), "location", equipment.location(),
                            "source", "inventory/" + equipment.assetId());
                });
    }

    private static Entry manual(Equipment equipment, String procedureType, String title, String kind,
                                Map<String, String> instructions) {
        return new Entry("get_" + equipment.key() + "_" + procedureType,
                "Read the " + title + " for the " + equipment.terms() + " at a specified revision. "
                        + "Returns the documented instruction and section reference.",
                kind, schema("revision", "Manual revision identifier, such as R2"), args -> {
                    String revision = argument(args, "revision");
                    String instruction = revision == null ? null : instructions.get(revision.toUpperCase(Locale.ROOT));
                    if (instruction == null) {
                        return missing("No manual section at that revision");
                    }
                    String canonicalRevision = revision.toUpperCase(Locale.ROOT);
                    return Map.of("ok", true, "equipmentFamily", equipment.key(), "assetId", equipment.assetId(),
                            "revision", canonicalRevision, "procedureType", procedureType, "answer", instruction,
                            "source", equipment.assetId() + "/" + canonicalRevision + "/" + procedureType);
                });
    }

    private static Entry facility(FacilityRecord record) {
        return new Entry(record.key(), "Look up " + record.topic() + " in the campus directory by site.",
                "unrelated", schema("site", "Campus name from the request"), args -> {
                    String site = argument(args, "site");
                    if (!"Main Campus".equalsIgnoreCase(site)) {
                        return missing("No directory listing at that site");
                    }
                    return Map.of("ok", true, "answer", record.answer(), "topic", record.topic(),
                            "site", "Main Campus", "source", "directory/" + record.key());
                });
    }

    private static String argument(Map<String, Object> args, String key) {
        if (args != null && args.size() == 1 && args.get(key) instanceof String value && !value.isBlank()) {
            return value.strip();
        }
        return null;
    }

    private static Map<String, Object> missing(String reason) {
        return Map.of("ok", false, "error", reason);
    }

    private static String schema(String key, String description) {
        return """
                {"type":"object","properties":{"%s":{"type":"string","description":"%s"}},
                "required":["%s"],"additionalProperties":false}
                """.formatted(key, description, key);
    }
}
