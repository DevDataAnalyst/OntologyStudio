/*
 * Semantic Layer SDK extractor for Ontology Studio.
 *
 * Retrieves a .unx universe from the BO CMS, loads its business layer (.blx) and data foundation (.dfx) and writes
 * universe.json in the Ontology Studio extract-bundle format (docs/sapbo/extract-bundle.md): the Data Foundation
 * (tables, aliases, derived tables, columns, joins, contexts) and every Business Layer object with its SQL, which
 * the BO REST API does not expose. The app reads the file from a Unity Catalog Volume or a folder and merges it
 * with what it pulls over REST, so nobody packages or uploads a zip.
 *
 * Adapted from starschema/business-objects-universe-extractor (ExtractBOBJMetaData: logon, retrieveUniverse,
 * recursive business layer walk, getAllUniverses CMS query, folder paths).
 *   MIT License, Copyright (c) 2006,2022 Starschema Ltd. See NOTICE in the repository root.
 * Methods whose names differ between SL SDK releases are called by reflection, so one build works on 4.1 to 4.3.
 *
 * Usage:
 *   java ... ontologystudio.sapbo.SlExtractor --server bo-cms:6400 --user svc --auth secEnterprise
 *        --universe "Finance/CNR Finance.unx" --work C:\sl-work --out C:\sapbo-extracts [--list]
 * The password comes from the BO_PASSWORD environment variable.
 */
package ontologystudio.sapbo;

import java.io.File;
import java.io.FileOutputStream;
import java.io.OutputStreamWriter;
import java.io.Writer;
import java.lang.reflect.Method;
import java.nio.charset.StandardCharsets;
import java.text.SimpleDateFormat;
import java.util.ArrayList;
import java.util.Collection;
import java.util.Date;
import java.util.IdentityHashMap;
import java.util.Iterator;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.TimeZone;

import com.google.gson.Gson;
import com.google.gson.GsonBuilder;
import com.crystaldecisions.sdk.framework.CrystalEnterprise;
import com.crystaldecisions.sdk.framework.IEnterpriseSession;
import com.crystaldecisions.sdk.occa.infostore.IInfoObject;
import com.crystaldecisions.sdk.occa.infostore.IInfoObjects;
import com.crystaldecisions.sdk.occa.infostore.IInfoStore;
import com.sap.sl.sdk.authoring.businesslayer.BlContainer;
import com.sap.sl.sdk.authoring.businesslayer.BlItem;
import com.sap.sl.sdk.authoring.businesslayer.Dimension;
import com.sap.sl.sdk.authoring.businesslayer.Filter;
import com.sap.sl.sdk.authoring.businesslayer.Folder;
import com.sap.sl.sdk.authoring.businesslayer.Measure;
import com.sap.sl.sdk.authoring.businesslayer.RelationalBusinessLayer;
import com.sap.sl.sdk.authoring.cms.CmsResourceService;
import com.sap.sl.sdk.authoring.datafoundation.DataFoundation;
import com.sap.sl.sdk.authoring.local.LocalResourceService;
import com.sap.sl.sdk.framework.SlContext;
import com.sap.sl.sdk.framework.cms.CmsSessionService;

public class SlExtractor {

    private final Map<String, String> args = new LinkedHashMap<String, String>();
    private SlContext ctx;
    private IEnterpriseSession session;
    private final Map<Object, String> tableIds = new IdentityHashMap<Object, String>();
    private final Map<Object, String> joinIds = new IdentityHashMap<Object, String>();
    private final List<String> notes = new ArrayList<String>();

    public static void main(String[] argv) throws Exception {
        SlExtractor x = new SlExtractor();
        for (int i = 0; i < argv.length; i++) {
            String a = argv[i];
            if (a.startsWith("--")) {
                boolean flag = i + 1 >= argv.length || argv[i + 1].startsWith("--");
                x.args.put(a.substring(2), flag ? "true" : argv[++i]);
            }
        }
        int code = x.run();
        System.exit(code);
    }

    private String arg(String name, String env, String dflt) {
        String v = args.get(name);
        if (v == null && env != null) v = System.getenv(env);
        return v == null ? dflt : v;
    }

    int run() throws Exception {
        String server = arg("server", "BO_CMS", null);
        String user = arg("user", "BO_USER", null);
        String pwd = System.getenv("BO_PASSWORD");
        String auth = arg("auth", "BO_AUTH", "secEnterprise");
        if (server == null || user == null || pwd == null) {
            System.err.println("Needs --server <cms:port>, --user <name> and the BO_PASSWORD environment variable.");
            return 2;
        }
        ctx = SlContext.create();
        session = CrystalEnterprise.getSessionMgr().logon(user, pwd, server, auth);
        ctx.getService(CmsSessionService.class).setSession(session);
        try {
            if ("true".equals(args.get("list")) || args.get("universe") == null) {
                for (String u : allUniverses()) System.out.println(u);
                return 0;
            }
            String universe = args.get("universe").replace('\\', '/');
            if (!universe.toLowerCase().endsWith(".unx")) universe += ".unx";
            File work = new File(arg("work", null, System.getProperty("java.io.tmpdir") + File.separator + "sl-work"));
            work.mkdirs();
            File out = new File(arg("out", null, "sapbo-extracts"));
            Map<String, Object> doc = extract(universe, work.getAbsolutePath());
            String display = String.valueOf(doc.get("name"));
            File dir = new File(out, display);
            dir.mkdirs();
            write(new File(dir, "universe.json"), doc);
            Map<String, Object> manifest = new LinkedHashMap<String, Object>();
            manifest.put("bundle_version", "0.1");
            manifest.put("extractor", "tools/sapbo-sl-extractor (Semantic Layer Java SDK)");
            manifest.put("extracted_at", now());
            manifest.put("universe", doc.get("id"));
            manifest.put("notes", notes);
            write(new File(dir, "manifest.json"), manifest);
            System.out.println("Wrote " + new File(dir, "universe.json").getAbsolutePath());
            return 0;
        } finally {
            session.logoff();
        }
    }

    // ------------------------------------------------------------------ universe retrieval (as in Starschema)
    @SuppressWarnings("unchecked")
    Map<String, Object> extract(String repoPath, String work) throws Exception {
        CmsResourceService cms = ctx.getService(CmsResourceService.class);
        LocalResourceService local = ctx.getService(LocalResourceService.class);
        String rel = repoPath.startsWith("/") ? repoPath.substring(1) : repoPath;
        String blxPath = cms.retrieveUniverse(CmsResourceService.UNIVERSES_ROOT + "/" + rel, work, true);
        RelationalBusinessLayer bl = (RelationalBusinessLayer) local.load(blxPath);
        DataFoundation df = (DataFoundation) local.load(bl.getDataFoundationPath());

        String file = rel.contains("/") ? rel.substring(rel.lastIndexOf('/') + 1) : rel;
        String display = file.replaceAll("(?i)\\.unx$", "");
        Map<String, Object> u = new LinkedHashMap<String, Object>();
        u.put("id", str(call(bl, "getIdentifier")) != null ? str(call(bl, "getIdentifier")) : display);
        u.put("name", display);
        u.put("type", "unx");
        u.put("description", nz(str(call(bl, "getDescription"))));
        u.put("connection", connection(df));
        u.put("dataFoundation", dataFoundation(df));
        Map<String, Object> blOut = new LinkedHashMap<String, Object>();
        List<Map<String, Object>> items = new ArrayList<Map<String, Object>>();
        walk(bl.getRootFolder(), display, items);
        blOut.put("items", items);
        blOut.put("parameters", parameters(bl));
        blOut.put("hierarchies", new ArrayList<Object>());
        blOut.put("securityProfiles", new ArrayList<Object>());
        u.put("businessLayer", blOut);
        return u;
    }

    List<String> allUniverses() throws Exception {
        IInfoStore store = (IInfoStore) session.getService("InfoStore");
        IInfoObjects objs = store.query("SELECT * FROM CI_APPOBJECTS WHERE SI_KIND = 'DSL.MetaDataFile'");
        List<String> out = new ArrayList<String>();
        for (Iterator<?> it = objs.iterator(); it.hasNext(); ) {
            IInfoObject o = (IInfoObject) it.next();
            String p = folderPath(o);
            out.add(p.isEmpty() ? o.getTitle() : p + "/" + o.getTitle());
        }
        return out;
    }

    private String folderPath(IInfoObject o) throws Exception {
        IInfoObject parent = o.getParent();
        if (parent != null && !"Universes".equals(parent.getTitle())
                && parent.getKind() != null && parent.getKind().toLowerCase().contains("folder")) {
            String p = folderPath(parent);
            return p.isEmpty() ? parent.getTitle() : p + "/" + parent.getTitle();
        }
        return "";
    }

    // ------------------------------------------------------------------ data foundation
    private Map<String, Object> connection(DataFoundation df) {
        Map<String, Object> c = new LinkedHashMap<String, Object>();
        Object conn = call(df, "getConnection", "getConnections");
        if (conn instanceof Collection && !((Collection<?>) conn).isEmpty()) conn = ((Collection<?>) conn).iterator().next();
        String name = str(call(conn, "getName", "getConnectionName"));
        if (name == null && conn instanceof String) name = (String) conn;
        c.put("name", name);
        String db = nz(str(call(conn, "getDatabaseName", "getNetworkLayerName", "getDatabase")));
        c.put("dialect", dialect(db + " " + nz(name)));
        c.put("engine", db.isEmpty() ? null : db);
        c.put("qualifier", null);
        return c;
    }

    private static String dialect(String s) {
        String t = s.toLowerCase();
        if (t.contains("oracle")) return "oracle";
        if (t.contains("teradata")) return "teradata";
        if (t.contains("sql server") || t.contains("mssql")) return "tsql";
        if (t.contains("hana")) return "hana";
        if (t.contains("db2")) return "db2";
        if (t.contains("postgres")) return "postgres";
        if (t.contains("mysql")) return "mysql";
        if (t.contains("snowflake")) return "snowflake";
        return "";
    }

    private Map<String, Object> dataFoundation(DataFoundation df) {
        Map<String, Object> out = new LinkedHashMap<String, Object>();
        List<Map<String, Object>> tables = new ArrayList<Map<String, Object>>();
        for (Object t : list(call(df, "getTables"))) {
            String name = str(call(t, "getName"));
            String id = "T_" + ident(name);
            tableIds.put(t, name);
            Map<String, Object> m = new LinkedHashMap<String, Object>();
            m.put("id", id);
            m.put("name", name);
            String cls = t.getClass().getSimpleName().toLowerCase();
            Object original = call(t, "getOriginalTable", "getAliasedTable");
            Object expr = call(t, "getExpression", "getSql");
            if (cls.contains("alias") || original != null) {
                m.put("type", "alias");
                m.put("aliasOf", str(call(original, "getName")));
            } else if (cls.contains("derived")) {
                m.put("type", "derived");
                m.put("sql", str(expr));
            } else {
                m.put("type", "table");
            }
            m.put("qualifier", str(call(t, "getOwner", "getQualifier", "getSchema")));
            List<Map<String, Object>> cols = new ArrayList<Map<String, Object>>();
            List<String> keys = new ArrayList<String>();
            for (Object c : list(call(t, "getColumns"))) {
                Map<String, Object> cm = new LinkedHashMap<String, Object>();
                String cn = str(call(c, "getName", "getBusinessName"));
                cm.put("name", cn);
                cm.put("dataType", str(call(c, "getDataType", "getType")));
                cols.add(cm);
                Object key = call(c, "isPrimaryKey", "isKey");
                if (Boolean.TRUE.equals(key)) keys.add(cn);
            }
            m.put("columns", cols);
            if (!keys.isEmpty()) m.put("primary_key", keys);
            tables.add(m);
        }
        List<Map<String, Object>> joins = new ArrayList<Map<String, Object>>();
        int n = 0;
        for (Object j : list(call(df, "getJoins"))) {
            String id = String.format("J%02d", ++n);
            joinIds.put(j, id);
            Map<String, Object> m = new LinkedHashMap<String, Object>();
            m.put("id", id);
            m.put("expression", str(call(j, "getExpression")));
            m.put("cardinality", cardinality(j));
            Object outer = call(j, "getOuterType", "getOuterJoinType", "isOuter");
            m.put("outer", outer != null && !"false".equalsIgnoreCase(str(outer)) && !str(outer).toUpperCase().contains("NONE"));
            Object shortcut = call(j, "isShortcut");
            m.put("shortcut", Boolean.TRUE.equals(shortcut) || j.getClass().getSimpleName().toLowerCase().contains("shortcut"));
            joins.add(m);
        }
        List<Map<String, Object>> contexts = new ArrayList<Map<String, Object>>();
        for (Object c : list(call(df, "getContexts"))) {
            Map<String, Object> m = new LinkedHashMap<String, Object>();
            String name = str(call(c, "getName"));
            m.put("id", "C_" + ident(name));
            m.put("name", name);
            m.put("description", nz(str(call(c, "getDescription"))));
            List<String> ids = new ArrayList<String>();
            for (Object j : list(call(c, "getIncludedJoins", "getJoins"))) {
                String jid = joinIds.get(j);
                if (jid != null) ids.add(jid);
            }
            m.put("joins", ids);
            contexts.add(m);
        }
        out.put("tables", tables);
        out.put("joins", joins);
        out.put("contexts", contexts);
        return out;
    }

    /** "N-1" style cardinality, or null when the join has none (it is then flagged by the app). */
    private String cardinality(Object j) {
        Object c = call(j, "getCardinality");
        if (c != null) {
            String s = str(c).toUpperCase().replace("_", "");
            if (s.contains("NONE") || s.contains("UNKNOWN")) return null;
            if (s.contains("MANYTOONE") || s.equals("N1")) return "N-1";
            if (s.contains("ONETOMANY") || s.equals("1N")) return "1-N";
            if (s.contains("ONETOONE") || s.equals("11")) return "1-1";
            if (s.contains("MANYTOMANY") || s.equals("NN")) return "N-N";
        }
        Object l = call(j, "getLeftCardinality"), r = call(j, "getRightCardinality");
        if (l != null && r != null) {
            String a = str(l).toUpperCase().contains("ONE") ? "1" : "N";
            String b = str(r).toUpperCase().contains("ONE") ? "1" : "N";
            return a + "-" + b;
        }
        return null;
    }

    // ------------------------------------------------------------------ business layer (Starschema's recursive walk)
    private void walk(BlItem item, String path, List<Map<String, Object>> out) {
        List<BlItem> kids = null;
        String here = path;
        if (item instanceof Folder) {
            Folder f = (Folder) item;
            String name = f.getName();
            if (f.getParent() != null && name != null && !name.isEmpty()) here = path + "\\" + name;
            kids = f.getChildren();
        } else {
            kids = new ArrayList<BlItem>();
            for (Object o : list(call(item, "getChildren"))) if (o instanceof BlItem) kids.add((BlItem) o);
        }
        if (kids == null) return;
        for (BlItem k : kids) {
            if (k instanceof Folder) {
                walk(k, here, out);
                continue;
            }
            if (k instanceof Measure) out.add(object(k, "Measure", here));
            else if (k instanceof Dimension) {
                out.add(object(k, "Dimension", here));
                for (BlItem a : ((Dimension) k).getChildren()) out.add(object(a, "Attribute", here));
            } else if (k instanceof Filter) out.add(object(k, "Filter", here));
            else if (k instanceof BlContainer) walk(k, here, out);   // e.g. a hierarchy or a nested container
        }
    }

    private Map<String, Object> object(BlItem it, String kind, String path) {
        Map<String, Object> m = new LinkedHashMap<String, Object>();
        m.put("id", it.getIdentifier());
        m.put("type", kind);
        m.put("path", path);
        m.put("name", it.getName());
        m.put("description", nz(str(call(it, "getDescription"))));
        String state = str(it.getState());
        m.put("state", state == null ? "Active" : state.substring(0, 1).toUpperCase() + state.substring(1).toLowerCase());
        m.put("hidden", state != null && state.toUpperCase().contains("HIDDEN"));
        Object binding = call(it, "getBinding");
        String select = str(call(binding, "getSelect"));
        String where = str(call(binding, "getWhere"));
        if (where == null) where = str(call(it, "getWhere"));
        if ("Filter".equals(kind)) {
            m.put("where", where);
        } else {
            if (select != null) m.put("select", select);
            if (where != null && !where.trim().isEmpty()) m.put("where", where);
            m.put("dataType", type(str(call(it, "getDataType"))));
        }
        if ("Measure".equals(kind)) {
            String proj = str(call(binding, "getProjectionFunction"));
            if (proj == null) proj = str(call(it, "getProjectionFunction", "getAggregationFunction"));
            m.put("projection", proj == null ? "Sum" : proj.substring(0, 1).toUpperCase() + proj.substring(1).toLowerCase());
        } else if (!"Filter".equals(kind)) {
            m.put("projection", "None");
        }
        return m;
    }

    private static String type(String t) {
        if (t == null) return null;
        String s = t.toLowerCase();
        if (s.contains("date") && s.contains("time")) return "DateTime";
        if (s.contains("date")) return "Date";
        if (s.contains("num") || s.contains("int") || s.contains("decimal") || s.contains("double")) return "Numeric";
        if (s.contains("bool")) return "Boolean";
        return "String";
    }

    private List<Map<String, Object>> parameters(RelationalBusinessLayer bl) {
        List<Map<String, Object>> out = new ArrayList<Map<String, Object>>();
        for (Object p : list(call(bl, "getParameters"))) {
            Map<String, Object> m = new LinkedHashMap<String, Object>();
            String name = str(call(p, "getName"));
            m.put("id", "P_" + ident(name));
            m.put("name", nz(str(call(p, "getPrompt", "getPromptText"))).isEmpty() ? name : str(call(p, "getPrompt", "getPromptText")));
            m.put("dataType", type(str(call(p, "getDataType"))));
            m.put("multi", Boolean.TRUE.equals(call(p, "isMultipleValues", "isMultiValue")));
            m.put("optional", Boolean.TRUE.equals(call(p, "isOptional")));
            m.put("default", new ArrayList<Object>());
            out.add(m);
        }
        return out;
    }

    // ------------------------------------------------------------------ helpers
    /** Call the first no-argument method that exists; null when none does or it throws. */
    private Object call(Object o, String... names) {
        if (o == null) return null;
        for (String n : names) {
            try {
                Method m = o.getClass().getMethod(n);
                return m.invoke(o);
            } catch (NoSuchMethodException e) {
                // try the next name
            } catch (Exception e) {
                notes.add(o.getClass().getSimpleName() + "." + n + ": " + e);
                return null;
            }
        }
        return null;
    }

    private static List<?> list(Object o) {
        if (o instanceof List) return (List<?>) o;
        if (o instanceof Collection) return new ArrayList<Object>((Collection<?>) o);
        return new ArrayList<Object>();
    }

    private static String str(Object o) {
        return o == null ? null : String.valueOf(o);
    }

    private static String nz(String s) {
        return s == null ? "" : s;
    }

    private static String ident(String s) {
        return nz(s).toUpperCase().replaceAll("[^A-Z0-9]+", "_").replaceAll("^_|_$", "");
    }

    private static String now() {
        SimpleDateFormat f = new SimpleDateFormat("yyyy-MM-dd'T'HH:mm:ss'Z'");
        f.setTimeZone(TimeZone.getTimeZone("UTC"));
        return f.format(new Date());
    }

    private static void write(File f, Object o) throws Exception {
        Gson gson = new GsonBuilder().setPrettyPrinting().disableHtmlEscaping().serializeNulls().create();
        Writer w = new OutputStreamWriter(new FileOutputStream(f), StandardCharsets.UTF_8);
        try {
            gson.toJson(o, w);
        } finally {
            w.close();
        }
    }
}
