#include <glib-unix.h>
#include <gtk/gtk.h>
#include <signal.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>
#include <webkit/webkit.h>
#ifdef HAVE_LAYER_SHELL
#include <gtk4-layer-shell.h>
#endif

typedef struct {
    GtkWindow *window;
    GMainLoop *loop;
    GUri *origin;
    gboolean ready;
    gboolean user_closed;
} Panel;

static gboolean local_uri(const Panel *panel, GUri *uri)
{
    return uri && !g_uri_get_userinfo(uri) &&
           g_strcmp0(g_uri_get_scheme(uri), "http") == 0 &&
           g_strcmp0(g_uri_get_host(uri), "127.0.0.1") == 0 &&
           g_uri_get_port(uri) == g_uri_get_port(panel->origin);
}

static gboolean dismiss(gpointer data)
{
    Panel *panel = data;
    g_main_loop_quit(panel->loop);
    return G_SOURCE_CONTINUE;
}

static gboolean parent_closed(int fd, GIOCondition condition, gpointer data)
{
    (void)fd;
    (void)condition;
    return dismiss(data);
}

static void user_close(Panel *panel)
{
    panel->user_closed = TRUE;
    dismiss(panel);
}

static gboolean close_window(GtkWindow *window, gpointer data)
{
    (void)window;
    user_close(data);
    return TRUE;
}

static gboolean key_pressed(GtkEventControllerKey *controller, guint key, guint code,
                            GdkModifierType modifiers, gpointer data)
{
    (void)code;
    if (key == GDK_KEY_Escape) {
        user_close(data);
        return TRUE;
    }
    WebKitWebView *view = WEBKIT_WEB_VIEW(gtk_event_controller_get_widget(GTK_EVENT_CONTROLLER(controller)));
    if (key == GDK_KEY_Left && (modifiers & GDK_ALT_MASK) && webkit_web_view_can_go_back(view)) {
        webkit_web_view_go_back(view);
        return TRUE;
    }
    return FALSE;
}

static void notify_parent(const char *message)
{
    puts(message);
    fflush(stdout);
}

static gboolean decide_policy(WebKitWebView *view, WebKitPolicyDecision *decision,
                              WebKitPolicyDecisionType type, gpointer data)
{
    Panel *panel = data;
    if (type != WEBKIT_POLICY_DECISION_TYPE_NAVIGATION_ACTION &&
        type != WEBKIT_POLICY_DECISION_TYPE_NEW_WINDOW_ACTION)
        return FALSE;
    WebKitNavigationPolicyDecision *nav = WEBKIT_NAVIGATION_POLICY_DECISION(decision);
    WebKitNavigationAction *action = webkit_navigation_policy_decision_get_navigation_action(nav);
    WebKitURIRequest *request = webkit_navigation_action_get_request(action);
    const char *target = webkit_uri_request_get_uri(request);
    g_autoptr(GUri) uri = g_uri_parse(target, G_URI_FLAGS_NONE, NULL);
    if (local_uri(panel, uri) && type == WEBKIT_POLICY_DECISION_TYPE_NAVIGATION_ACTION)
        return FALSE;
    webkit_policy_decision_ignore(decision);
    if (!webkit_navigation_action_is_user_gesture(action) || !panel->ready)
        return TRUE;

    g_autoptr(GUri) source = g_uri_parse(webkit_web_view_get_uri(view), G_URI_FLAGS_NONE, NULL);
    if (!local_uri(panel, source))
        return TRUE;
    if (strcmp(target, "crossfeed-widget:close") == 0)
        user_close(panel);
    else if (strcmp(target, "crossfeed-widget:console") == 0)
        notify_parent("console");
    else if (local_uri(panel, uri))
        webkit_web_view_load_request(view, request);
    else if (uri && g_uri_get_host(uri) && !g_uri_get_userinfo(uri) &&
             (g_str_equal(g_uri_get_scheme(uri), "http") || g_str_equal(g_uri_get_scheme(uri), "https"))) {
        g_autoptr(GtkUriLauncher) launcher = gtk_uri_launcher_new(target);
        gtk_uri_launcher_launch(launcher, panel->window, NULL, NULL, NULL);
    }
    return TRUE;
}

static void load_changed(WebKitWebView *view, WebKitLoadEvent event, gpointer data)
{
    Panel *panel = data;
    if (event != WEBKIT_LOAD_FINISHED || panel->ready)
        return;
    g_autoptr(GUri) uri = g_uri_parse(webkit_web_view_get_uri(view), G_URI_FLAGS_NONE, NULL);
    if (local_uri(panel, uri) && g_str_equal(g_uri_get_path(uri), "/panel")) {
        panel->ready = TRUE;
        notify_parent("ready");
    } else {
        dismiss(panel);
    }
}

static gboolean load_failed(WebKitWebView *view, WebKitLoadEvent event, const char *uri,
                            GError *error, gpointer data)
{
    (void)view;
    (void)event;
    (void)uri;
    (void)error;
    Panel *panel = data;
    if (!panel->ready)
        dismiss(panel);
    return !panel->ready;
}

static void process_terminated(WebKitWebView *view, WebKitWebProcessTerminationReason reason, gpointer data)
{
    (void)view;
    (void)reason;
    dismiss(data);
}

static gboolean configure_layer(GtkWindow *window, const char *corner)
{
#ifdef HAVE_LAYER_SHELL
    if (gtk_layer_is_supported()) {
        GtkLayerShellEdge side = g_str_has_suffix(corner, "right") ? GTK_LAYER_SHELL_EDGE_RIGHT : GTK_LAYER_SHELL_EDGE_LEFT;
        GtkLayerShellEdge edge = g_str_has_prefix(corner, "top") ? GTK_LAYER_SHELL_EDGE_TOP : GTK_LAYER_SHELL_EDGE_BOTTOM;
        gtk_layer_init_for_window(window);
        gtk_layer_set_namespace(window, "crossfeed");
        gtk_layer_set_layer(window, GTK_LAYER_SHELL_LAYER_TOP);
        gtk_layer_set_keyboard_mode(window, GTK_LAYER_SHELL_KEYBOARD_MODE_ON_DEMAND);
        gtk_layer_set_anchor(window, side, TRUE);
        gtk_layer_set_anchor(window, edge, TRUE);
        gtk_layer_set_margin(window, side, 8);
        gtk_layer_set_margin(window, edge, 8);
        gtk_layer_set_exclusive_zone(window, 0);
        return TRUE;
    }
#else
    (void)window;
    (void)corner;
#endif
    return FALSE;
}

int main(int argc, char **argv)
{
    g_autofree char *corner_option = NULL;
    int width = 330, height = 640;
    const GOptionEntry options[] = {
        {"corner", 0, 0, G_OPTION_ARG_STRING, &corner_option, "Corner on layer-shell desktops", "CORNER"},
        {"width", 0, 0, G_OPTION_ARG_INT, &width, "Window width in logical pixels", "PX"},
        {"height", 0, 0, G_OPTION_ARG_INT, &height, "Window height in logical pixels", "PX"},
        {NULL}
    };
    g_autoptr(GOptionContext) args = g_option_context_new("- Crossfeed panel window");
    g_option_context_add_main_entries(args, options, NULL);
    if (!g_option_context_parse(args, &argc, &argv, NULL) || argc != 1)
        return 2;
    const char *corner = corner_option ? corner_option : g_getenv("CROSSFEED_WIDGET_CORNER");
    if (!corner || !*corner)
        corner = "bottom-right";
    if ((!g_str_equal(corner, "bottom-right") && !g_str_equal(corner, "top-right") &&
         !g_str_equal(corner, "bottom-left") && !g_str_equal(corner, "top-left")) ||
        width < 200 || width > 2048 || height < 240 || height > 2048) {
        fputs("Invalid panel corner or window size.\n", stderr);
        return 2;
    }

    char url[8192];
    if (!fgets(url, sizeof url, stdin) || !strchr(url, '\n'))
        return 2;
    g_strchomp(url);
    g_autoptr(GUri) launch = g_uri_parse(url, G_URI_FLAGS_NONE, NULL);
    Panel panel = {.origin = launch};
    if (!launch || !local_uri(&panel, launch) || g_uri_get_port(launch) < 1 ||
        !g_str_equal(g_uri_get_path(launch), "/login"))
        return 2;

    /* WebKitGTK 6 uses a sandbox by default. Do not inherit its disable override. */
    g_unsetenv("WEBKIT_DISABLE_SANDBOX_THIS_IS_DANGEROUS");
    if (!gtk_init_check())
        return 1;

    g_autoptr(GMainLoop) loop = g_main_loop_new(NULL, FALSE);
    panel.loop = loop;
    panel.window = GTK_WINDOW(gtk_window_new());
    gtk_window_set_title(panel.window, "Crossfeed");
    gtk_window_set_default_size(panel.window, width, height);
    gtk_window_set_resizable(panel.window, FALSE);
    gtk_window_set_decorated(panel.window, !configure_layer(panel.window, corner));

    g_autoptr(WebKitNetworkSession) session = webkit_network_session_new_ephemeral();
    WebKitWebView *view = g_object_new(WEBKIT_TYPE_WEB_VIEW, "network-session", session, NULL);
    WebKitUserScript *script = webkit_user_script_new(
        "if (location.pathname === '/panel') document.documentElement.classList.add('widget-host');",
        WEBKIT_USER_CONTENT_INJECT_TOP_FRAME, WEBKIT_USER_SCRIPT_INJECT_AT_DOCUMENT_END, NULL, NULL);
    webkit_user_content_manager_add_script(webkit_web_view_get_user_content_manager(view), script);
    webkit_user_script_unref(script);
    g_signal_connect(view, "decide-policy", G_CALLBACK(decide_policy), &panel);
    g_signal_connect(view, "load-changed", G_CALLBACK(load_changed), &panel);
    g_signal_connect(view, "load-failed", G_CALLBACK(load_failed), &panel);
    g_signal_connect(view, "web-process-terminated", G_CALLBACK(process_terminated), &panel);

    GtkEventController *keys = gtk_event_controller_key_new();
    gtk_event_controller_set_propagation_phase(keys, GTK_PHASE_CAPTURE);
    g_signal_connect(keys, "key-pressed", G_CALLBACK(key_pressed), &panel);
    gtk_widget_add_controller(GTK_WIDGET(view), keys);
    gtk_window_set_child(panel.window, GTK_WIDGET(view));
    g_signal_connect(panel.window, "close-request", G_CALLBACK(close_window), &panel);
    guint term = g_unix_signal_add(SIGTERM, dismiss, &panel);
    /* The tray owns the read end of stdout, including when it terminates unexpectedly. */
    guint parent = g_unix_fd_add(STDOUT_FILENO, G_IO_ERR | G_IO_HUP, parent_closed, &panel);

    gtk_window_present(panel.window);
    webkit_web_view_load_uri(view, url);
    g_main_loop_run(loop);

    g_source_remove(term);
    g_source_remove(parent);
    gtk_window_destroy(panel.window);
    return panel.ready || panel.user_closed ? 0 : 1;
}
