/*
 * Repository extractor for Ontology Studio: the parts of a BO repository the RESTful web services don't expose.
 *
 *   --security   explicit access rights on folders, universes, connections and documents (BI Platform Java SDK,
 *                ISecurityInfo2): one CSV row per object x principal x role/right -> security.csv
 *   --crystal    Crystal Reports definitions (Report Application Server SDK, opened read-only from the CMS):
 *                tables, links, formulas, parameters, SQL commands, record selection, subreports -> crystal.json
 *
 * Both read the CMS in batches (SELECT TOP n ... WHERE SI_ID > last ORDER BY SI_ID), so they work on large
 * repositories; --max caps the number of objects. Add the output files to the repository scan in Ontology Studio
 * (or `python -m modules.sapbo repo --add security.csv crystal.json`).
 *
 * Every SDK call goes through reflection, so the tool compiles against the BI Platform SDK alone and keeps going
 * when a method is named differently on a release; failed calls are listed under "notes" in crystal.json and in
 * security_notes.txt.
 *
 * Usage (password in BO_PASSWORD):
 *   java ... ontologystudio.sapbo.RepoExtractor --server bo-cms:6400 --user svc --security --out C:\sapbo-extracts
 *   java ... ontologystudio.sapbo.RepoExtractor --server bo-cms:6400 --user svc --crystal --out C:\sapbo-extracts
 * Status: compiled against stand-in interfaces only; not yet run on a real BI 4.x CMS.
 */
package ontologystudio.sapbo;

import java.io.File;
import java.io.FileOutputStream;
import java.io.OutputStreamWriter;
import java.io.PrintWriter;
import java.io.Writer;
import java.lang.reflect.Method;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Collection;
import java.util.Iterator;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;

import com.google.gson.Gson;
import com.google.gson.GsonBuilder;
import com.crystaldecisions.sdk.framework.CrystalEnterprise;
import com.crystaldecisions.sdk.framework.IEnterpriseSession;
import com.crystaldecisions.sdk.occa.infostore.IInfoObject;
import com.crystaldecisions.sdk.occa.infostore.IInfoObjects;
import com.crystaldecisions.sdk.occa.infostore.IInfoStore;

public class RepoExtractor {
    static final String[][] SECURED = {
        {"CI_INFOOBJECTS", "SI_KIND IN ('Folder','FavoritesFolder')"},
        {"CI_APPOBJECTS", "SI_KIND IN ('Universe','DSL.MetaDataFile','CCIS.DataConnection','MetaData.DataConnection')"},
        {"CI_INFOOBJECTS", "SI_INSTANCE = 0 AND SI_KIND IN ('Webi','CrystalReport','Excel','Pdf','Word','Publication',"
                + "'Analysis','Agnostic','Hyperlink')"},
    };
    private final Map<String, String> args = new LinkedHashMap<String, String>();
    private final List<String> notes = new ArrayList<String>();
    private IEnterpriseSession session;
    private IInfoStore store;

    public static void main(String[] argv) throws Exception {
        RepoExtractor x = new RepoExtractor();
        for (int i = 0; i < argv.length; i++) {
            String a = argv[i];
            if (a.startsWith("--")) {
                boolean flag = i + 1 >= argv.length || argv[i + 1].startsWith("--");
                x.args.put(a.substring(2), flag ? "true" : argv[++i]);
            }
        }
        System.exit(x.run());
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
        boolean security = "true".equals(args.get("security")), crystal = "true".equals(args.get("crystal"));
        if (server == null || user == null || pwd == null || !(security || crystal)) {
            System.err.println("Needs --server <cms:port>, --user <name>, BO_PASSWORD and --security and/or --crystal.");
            return 2;
        }
        File out = new File(arg("out", null, "sapbo-extracts"));
        out.mkdirs();
        int batch = Integer.parseInt(arg("batch", null, "500"));
        int max = Integer.parseInt(arg("max", null, "1000000"));
        session = CrystalEnterprise.getSessionMgr().logon(user, pwd, server, auth);
        store = (IInfoStore) session.getService("InfoStore");
        try {
            if (security) security(new File(out, "security.csv"), batch, max);
            if (crystal) crystal(new File(out, "crystal.json"), batch, max);
            return 0;
        } finally {
            session.logoff();
        }
    }

    // ------------------------------------------------------------------ batched CMS reads
    interface Visitor { void visit(IInfoObject o) throws Exception; }

    private int each(String table, String where, int batch, int max, Visitor v) throws Exception {
        long last = 0;
        int n = 0;
        while (n < max) {
            IInfoObjects objs = store.query("SELECT TOP " + Math.min(batch, max - n) + " * FROM " + table + " WHERE "
                    + where + " AND SI_ID > " + last + " ORDER BY SI_ID");
            int got = 0;
            for (Iterator<?> it = objs.iterator(); it.hasNext(); ) {
                IInfoObject o = (IInfoObject) it.next();
                last = Math.max(last, o.getID());
                got++;
                n++;
                try {
                    v.visit(o);
                } catch (Exception e) {
                    notes.add(o.getTitle() + " (" + o.getID() + "): " + e);
                }
            }
            if (got < batch) break;
        }
        return n;
    }

    // ------------------------------------------------------------------ security
    void security(File f, int batch, int max) throws Exception {
        final PrintWriter w = new PrintWriter(new OutputStreamWriter(new FileOutputStream(f), StandardCharsets.UTF_8));
        w.println("object_id,object_cuid,object_name,object_kind,principal_id,principal_name,principal_kind,"
                + "role,right,right_id,granted,inherited,scope");
        int total = 0;
        try {
            for (final String[] q : SECURED) {
                total += each(q[0], q[1], batch, max, new Visitor() {
                    public void visit(IInfoObject o) throws Exception {
                        Object si = call(o, "getSecurityInfo2");
                        if (si == null) si = call(o, "getSecurityInfo");
                        for (Object p : iter(call(si, "getExplicitPrincipals", "getObjectPrincipals"))) {
                            String[] base = {String.valueOf(o.getID()), str(call(o, "getCUID")), o.getTitle(),
                                    o.getKind(), str(call(p, "getID")), str(call(p, "getName")),
                                    str(call(p, "getKind", "getPrincipalKind")) };
                            String inh = str(call(p, "isInherited", "isInheritFolders"));
                            boolean any = false;
                            for (Object r : iter(call(p, "getRoles"))) {
                                row(w, base, str(call(r, "getTitle", "getName")), "", str(call(r, "getID")),
                                        "true", inh, "");
                                any = true;
                            }
                            for (Object r : iter(call(p, "getRights"))) {
                                Object d = call1(r, "getDescription", Locale.ENGLISH);
                                row(w, base, "", d == null ? str(call(r, "getName")) : str(d), str(call(r, "getID",
                                        "getBaseID")), str(call(r, "isGranted")), inh,
                                        str(call(r, "getScope", "getApplicableKind")));
                                any = true;
                            }
                            if (!any) row(w, base, str(call(p, "getRole", "getAccessLevel")), "", "", "", inh, "");
                        }
                    }
                });
            }
        } finally {
            w.close();
        }
        PrintWriter n = new PrintWriter(new OutputStreamWriter(new FileOutputStream(new File(f.getParentFile(),
                "security_notes.txt")), StandardCharsets.UTF_8));
        for (String s : notes) n.println(s);
        n.close();
        System.out.println("Wrote " + f.getAbsolutePath() + " (" + total + " objects, " + notes.size() + " notes)");
    }

    private static void row(PrintWriter w, String[] base, String role, String right, String rightId, String granted,
                            String inherited, String scope) {
        StringBuilder b = new StringBuilder();
        for (String s : base) b.append(csv(s)).append(',');
        b.append(csv(role)).append(',').append(csv(right)).append(',').append(csv(rightId)).append(',')
                .append(csv(granted)).append(',').append(csv(inherited)).append(',').append(csv(scope));
        w.println(b);
    }

    // ------------------------------------------------------------------ Crystal Reports
    void crystal(File f, int batch, int max) throws Exception {
        final Object factory = session.getService("RASReportFactory");
        final List<Map<String, Object>> reports = new ArrayList<Map<String, Object>>();
        each("CI_INFOOBJECTS", "SI_KIND = 'CrystalReport' AND SI_INSTANCE = 0", batch, max, new Visitor() {
            public void visit(IInfoObject o) throws Exception {
                Map<String, Object> r = new LinkedHashMap<String, Object>();
                r.put("id", String.valueOf(o.getID()));
                r.put("cuid", str(call(o, "getCUID")));
                r.put("name", o.getTitle());
                List<String> rnotes = new ArrayList<String>();
                Object doc = null;
                try {
                    doc = open(factory, o);
                } catch (Exception e) {
                    rnotes.add("open: " + e);
                }
                if (doc != null) {
                    try {
                        report(doc, r);
                    } finally {
                        call(doc, "close");
                    }
                }
                r.put("notes", rnotes);
                reports.add(r);
            }
        });
        Map<String, Object> outDoc = new LinkedHashMap<String, Object>();
        outDoc.put("extractor", "tools/sapbo-sl-extractor RepoExtractor --crystal (RAS SDK)");
        outDoc.put("reports", reports);
        outDoc.put("notes", notes);
        Gson gson = new GsonBuilder().setPrettyPrinting().disableHtmlEscaping().serializeNulls().create();
        Writer w = new OutputStreamWriter(new FileOutputStream(f), StandardCharsets.UTF_8);
        try {
            gson.toJson(outDoc, w);
        } finally {
            w.close();
        }
        System.out.println("Wrote " + f.getAbsolutePath() + " (" + reports.size() + " reports)");
    }

    /** IReportAppFactory.openDocument(IInfoObject, int options (0 = default, read-only), Locale). */
    private Object open(Object factory, IInfoObject o) throws Exception {
        for (Method m : factory.getClass().getMethods()) {
            Class<?>[] p = m.getParameterTypes();
            if (m.getName().equals("openDocument") && p.length == 3 && p[0].isInstance(o) && p[1] == int.class) {
                return m.invoke(factory, o, 0, Locale.getDefault());
            }
        }
        throw new IllegalStateException("RASReportFactory has no openDocument(IInfoObject, int, Locale)");
    }

    private void report(Object doc, Map<String, Object> r) {
        Object db = call(call(doc, "getDatabaseController"), "getDatabase");
        List<Map<String, Object>> tables = new ArrayList<Map<String, Object>>();
        List<Map<String, Object>> commands = new ArrayList<Map<String, Object>>();
        for (Object t : iter(call(db, "getTables"))) {
            Map<String, Object> m = new LinkedHashMap<String, Object>();
            m.put("name", str(call(t, "getName")));
            m.put("alias", str(call(t, "getAlias")));
            m.put("qualifier", str(call(t, "getQualifiedName")));
            Object ci = call(t, "getConnectionInfo");
            m.put("connection", str(call(call(ci, "getAttributes"), "toString")));
            List<Map<String, Object>> fields = new ArrayList<Map<String, Object>>();
            for (Object fl : iter(call(t, "getDataFields"))) {
                Map<String, Object> fm = new LinkedHashMap<String, Object>();
                fm.put("name", str(call(fl, "getName")));
                fm.put("type", str(call(fl, "getType")));
                fields.add(fm);
            }
            m.put("fields", fields);
            String sql = str(call(t, "getCommandText"));
            if (sql != null) {
                Map<String, Object> c = new LinkedHashMap<String, Object>();
                c.put("name", m.get("name"));
                c.put("sql", sql);
                commands.add(c);
            }
            tables.add(m);
        }
        r.put("tables", tables);
        r.put("commands", commands);
        List<Map<String, Object>> links = new ArrayList<Map<String, Object>>();
        for (Object l : iter(call(db, "getTableLinks"))) {
            Map<String, Object> m = new LinkedHashMap<String, Object>();
            m.put("from", str(call(l, "getSourceTableAlias")));
            m.put("to", str(call(l, "getTargetTableAlias")));
            m.put("join", str(call(l, "getJoinType")));
            m.put("fromFields", str(call(l, "getSourceFieldNames")));
            m.put("toFields", str(call(l, "getTargetFieldNames")));
            links.add(m);
        }
        r.put("links", links);
        Object dd = call(call(doc, "getDataDefController"), "getDataDefinition");
        List<Map<String, Object>> formulas = new ArrayList<Map<String, Object>>();
        for (Object fo : iter(call(dd, "getFormulaFields"))) {
            Map<String, Object> m = new LinkedHashMap<String, Object>();
            m.put("name", str(call(fo, "getName")));
            m.put("text", str(call(fo, "getText")));
            m.put("syntax", str(call(fo, "getSyntax")));
            formulas.add(m);
        }
        r.put("formulas", formulas);
        List<Map<String, Object>> params = new ArrayList<Map<String, Object>>();
        for (Object p : iter(call(dd, "getParameterFields"))) {
            Map<String, Object> m = new LinkedHashMap<String, Object>();
            m.put("name", str(call(p, "getName")));
            m.put("type", str(call(p, "getType")));
            m.put("prompt", str(call(p, "getDescription")));
            params.add(m);
        }
        r.put("parameters", params);
        r.put("selection", str(call(call(dd, "getRecordFilter"), "getFreeEditingText")));
        List<String> groups = new ArrayList<String>();
        for (Object g : iter(call(dd, "getGroups"))) groups.add(str(call(call(g, "getConditionField"), "getFormulaForm")));
        r.put("groups", groups);
        List<String> subs = new ArrayList<String>();
        for (Object s : iter(call(call(doc, "getSubreportController"), "getSubreportNames"))) subs.add(str(s));
        r.put("subreports", subs);
    }

    // ------------------------------------------------------------------ helpers
    private Object call(Object o, String... names) {
        if (o == null) return null;
        for (String n : names) {
            try {
                Method m = o.getClass().getMethod(n);
                return m.invoke(o);
            } catch (NoSuchMethodException e) {
                // next name
            } catch (Exception e) {
                notes.add(o.getClass().getSimpleName() + "." + n + ": " + e);
                return null;
            }
        }
        return null;
    }

    private Object call1(Object o, String name, Object a) {
        if (o == null) return null;
        for (Method m : o.getClass().getMethods()) {
            if (m.getName().equals(name) && m.getParameterTypes().length == 1 && m.getParameterTypes()[0].isInstance(a)) {
                try {
                    return m.invoke(o, a);
                } catch (Exception e) {
                    notes.add(o.getClass().getSimpleName() + "." + name + ": " + e);
                    return null;
                }
            }
        }
        return null;
    }

    private static List<Object> iter(Object o) {
        List<Object> out = new ArrayList<Object>();
        if (o == null) return out;
        if (o instanceof Collection) {
            out.addAll((Collection<?>) o);
        } else if (o instanceof Iterable) {
            for (Object x : (Iterable<?>) o) out.add(x);
        } else if (o.getClass().isArray()) {
            for (Object x : (Object[]) o) out.add(x);
        }
        return out;
    }

    private static String str(Object o) {
        return o == null ? null : String.valueOf(o);
    }

    private static String csv(String s) {
        if (s == null) return "";
        return s.contains(",") || s.contains("\"") || s.contains("\n") ? "\"" + s.replace("\"", "\"\"") + "\"" : s;
    }
}
