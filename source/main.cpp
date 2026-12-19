#define TESLA_INIT_IMPL // If you have more than one file using the tesla header, only define this in the main one
#include <tesla.hpp>    // The Tesla Header

#include "ovl_log.hpp"

#include <cstring>

#define OVL_VERSION "1.1.0"
#define SYSMODULE_PROGRAM_ID 0x420000000000000EULL
#define FTP_CONFIG_PATH "sdmc:/config/sys-ftpd/config.ini"

char hostname[128] = {0};

static const char* boolText(bool value) {
    return value ? "true" : "false";
}

struct FtpProbe {
	bool daemonRunning = false;
	u64 daemonPid = 0;
	Result daemonResult = 0;
	bool configPresent = false;
	bool userConfigured = false;
	bool passwordConfigured = false;
	bool anonymousEnabled = false;
	char port[16] = "5000";
};

// Read-only diagnostic probe: checks whether the sys-ftpd sysmodule is running
// and whether its config exists and has usable credentials. Secret values are
// intentionally reduced to booleans and never logged.
static FtpProbe probeSysFtp() {
	FtpProbe probe;

	u64 pid = 0;
	probe.daemonResult = pmdmntGetProcessId(&pid, SYSMODULE_PROGRAM_ID);
	probe.daemonPid = pid;
	probe.daemonRunning = R_SUCCEEDED(probe.daemonResult) && pid != 0;

	(void)fsdevMountSdmc();
	FILE* fp = fopen(FTP_CONFIG_PATH, "r");
	if (fp != nullptr) {
		probe.configPresent = true;
		char line[256];
		while (fgets(line, sizeof(line), fp) != nullptr) {
			char* newline = strpbrk(line, "\r\n");
			if (newline != nullptr) {
				*newline = '\0';
			}
			if (line[0] == '#' || line[0] == '[' || line[0] == '\0') {
				continue;
			}
			char* separator = strstr(line, ":=");
			if (separator == nullptr) {
				continue;
			}
			*separator = '\0';

			char* key = line;
			size_t keyLength = strlen(key);
			while (keyLength > 0 && (key[keyLength - 1] == ' ' || key[keyLength - 1] == '\t')) {
				key[--keyLength] = '\0';
			}

			char* value = separator + 2;
			while (*value == ' ' || *value == '\t') {
				value++;
			}
			char* inlineComment = strstr(value, " #");
			if (inlineComment != nullptr) {
				*inlineComment = '\0';
			}
			size_t valueLength = strlen(value);
			while (valueLength > 0 && (value[valueLength - 1] == ' ' || value[valueLength - 1] == '\t')) {
				value[--valueLength] = '\0';
			}

			if (strcmp(key, "user") == 0) {
				probe.userConfigured = value[0] != '\0';
			} else if (strcmp(key, "password") == 0) {
				probe.passwordConfigured = value[0] != '\0';
			} else if (strcmp(key, "anonymous") == 0) {
				probe.anonymousEnabled = strcmp(value, "1") == 0;
			} else if (strcmp(key, "port") == 0 && value[0] != '\0') {
				strncpy(probe.port, value, sizeof(probe.port) - 1);
				probe.port[sizeof(probe.port) - 1] = '\0';
			}
		}
		fclose(fp);
	}
	(void)fsdevUnmountDevice("sdmc");

	return probe;
}

class GuiTest : public tsl::Gui {
	public:
    	GuiTest() {
        	OVL_LOG_INFO("GuiTest: constructor");
    	}

    	virtual ~GuiTest() {
        	OVL_LOG_INFO("GuiTest: destructor");
    	}

    	// Called when this Gui gets loaded to create the UI
    	// Allocate all elements on the heap. libtesla will make sure to clean them up when not needed anymore
    	virtual tsl::elm::Element* createUI() override {
        	OVL_LOG_INFO("GuiTest::createUI: begin");

        	OVL_LOG_INFO("GuiTest::createUI: requesting sm session for gethostname");
        	int hostnameRc = -1;
			tsl::hlp::doWithSmSession([&hostnameRc]{
				OVL_LOG_INFO("GuiTest::createUI: sm session acquired");
				errno = 0;
				hostnameRc = gethostname(hostname, sizeof(hostname));
				OVL_LOG_INFO("GuiTest::createUI: gethostname returned rc=%d errno=%d hostname=\"%s\" length=%u",
					hostnameRc, errno, hostname, static_cast<unsigned>(strlen(hostname)));
				if (hostnameRc != 0) {
					OVL_LOG_ERROR("GuiTest::createUI: gethostname failed rc=%d errno=%d", hostnameRc, errno);
				} else if (hostname[0] == '\0') {
					OVL_LOG_WARN("GuiTest::createUI: gethostname succeeded but hostname is empty (network not ready?)");
				}
				OVL_LOG_INFO("GuiTest::createUI: releasing sm session");
            });
        	OVL_LOG_INFO("GuiTest::createUI: gethostname complete rc=%d hostname=\"%s\"", hostnameRc, hostname);

        	OVL_LOG_INFO("GuiTest::createUI: allocating OverlayFrame title=\"sys-ftpd-ovl\" version=\"v%s\"", OVL_VERSION);
        	auto frame = new tsl::elm::OverlayFrame("sys-ftpd-ovl", "v" OVL_VERSION);

        	// A list that can contain sub elements and handles scrolling
        	OVL_LOG_INFO("GuiTest::createUI: allocating List");
        	auto list = new tsl::elm::List();

        	OVL_LOG_INFO("GuiTest::createUI: adding IP list item value=\"%s\"", hostname);
        	list->addItem(new tsl::elm::ListItem("Ip : ", hostname));

        	OVL_LOG_INFO("GuiTest::createUI: probing sys-ftpd daemon and config");
        	FtpProbe probe = probeSysFtp();
        	bool credentialsReady = probe.anonymousEnabled ||
        		(probe.userConfigured && probe.passwordConfigured);
        	OVL_LOG_INFO("GuiTest::createUI: sys-ftpd probe daemon_running=%s pid=%llu result=0x%08X config_present=%s user_set=%s password_set=%s anonymous=%s port=%s credentials_ready=%s",
        		boolText(probe.daemonRunning),
        		static_cast<unsigned long long>(probe.daemonPid),
        		static_cast<unsigned>(probe.daemonResult),
        		boolText(probe.configPresent),
        		boolText(probe.userConfigured),
        		boolText(probe.passwordConfigured),
        		boolText(probe.anonymousEnabled),
        		probe.port,
        		boolText(credentialsReady));
        	if (!probe.daemonRunning) {
            	OVL_LOG_WARN("GuiTest::createUI: sys-ftpd sysmodule (0x420000000000000E) is not running; this overlay only displays status and cannot start FTP by itself");
        	}
        	if (!probe.configPresent) {
            	OVL_LOG_WARN("GuiTest::createUI: config missing at sdmc:/config/sys-ftpd/config.ini; sys-ftpd needs user+password or anonymous=1");
        	} else if (!credentialsReady) {
            	OVL_LOG_WARN("GuiTest::createUI: FTP credentials are not configured (empty user/password with anonymous=0); clients get 430 login rejection");
        	}
        	if (probe.daemonRunning && probe.configPresent && credentialsReady) {
            	OVL_LOG_INFO("GuiTest::createUI: sys-ftpd daemon running and credentials configured on port %s", probe.port);
        	}

        	const char* daemonText = probe.daemonRunning ? "Running" : "Not running";
        	const char* configText = !probe.configPresent
            	? "Missing"
            	: (credentialsReady ? "Ready" : "Credentials not set");
        	OVL_LOG_INFO("GuiTest::createUI: adding sys-ftpd status items daemon=\"%s\" config=\"%s\" port=\"%s\"",
        		daemonText, configText, probe.port);
        	list->addItem(new tsl::elm::ListItem("sys-ftpd : ", daemonText));
        	list->addItem(new tsl::elm::ListItem("Config : ", configText));
        	list->addItem(new tsl::elm::ListItem("Port : ", probe.port));

        	// Create and add a new list item to the list

        	// Add the list to the frame for it to be drawn
        	OVL_LOG_INFO("GuiTest::createUI: attaching list to frame");
        	frame->setContent(list);

        	// Return the frame to have it become the top level element of this Gui
        	OVL_LOG_INFO("GuiTest::createUI: end");
        	return frame;
    	}

    	// Called once every frame to update values
    	virtual void update() override {
        	m_frameCount++;
        	if (m_frameCount == 1) {
            	OVL_LOG_INFO("GuiTest::update: first frame callback");
        	} else if (m_frameCount % 600 == 0) {
            	OVL_LOG_INFO("GuiTest::update: heartbeat frames=%llu",
					static_cast<unsigned long long>(m_frameCount));
        	}
    	}

    	// Called once every frame to handle inputs not handled by other UI elements
    	virtual bool handleInput(u64 keysDown, u64 keysHeld, const HidTouchState &touchInput, HidAnalogStickState leftJoyStick, HidAnalogStickState rightJoyStick) override {
        	if (!m_inputCallbackSeen) {
            	m_inputCallbackSeen = true;
            	OVL_LOG_INFO("GuiTest::handleInput: first callback keysHeld=0x%016llX",
					static_cast<unsigned long long>(keysHeld));
        	}

        	if (keysDown != 0) {
            	OVL_LOG_INFO("GuiTest::handleInput: keysDown=0x%016llX keysHeld=0x%016llX touch=(%u,%u) left=(%d,%d) right=(%d,%d) -> consumed=false",
					static_cast<unsigned long long>(keysDown),
					static_cast<unsigned long long>(keysHeld),
					static_cast<unsigned>(touchInput.x),
					static_cast<unsigned>(touchInput.y),
					static_cast<int>(leftJoyStick.x),
					static_cast<int>(leftJoyStick.y),
					static_cast<int>(rightJoyStick.x),
					static_cast<int>(rightJoyStick.y));
        	}

        	return false;   // Return true here to singal the inputs have been consumed
    	}

	private:
    	unsigned long long m_frameCount = 0;
    	bool m_inputCallbackSeen = false;
};

class OverlayTest : public tsl::Overlay {
	public:
    	OverlayTest() {
        	OVL_LOG_INFO("OverlayTest: constructor");
    	}

    	virtual ~OverlayTest() {
        	OVL_LOG_INFO("OverlayTest: destructor");
    	}

        // libtesla already initialized fs, hid, pl, pmdmnt, hid:sys and set:sys
    	virtual void initServices() override {
        	OVL_LOG_INFO("OverlayTest::initServices: begin");
        	OVL_LOG_INFO("OverlayTest::initServices: end (no additional services needed)");
    	}  // Called at the start to initialize all services necessary for this Overlay
    	virtual void exitServices() override {
        	OVL_LOG_INFO("OverlayTest::exitServices: begin");
        	OVL_LOG_INFO("OverlayTest::exitServices: end");
    	}  // Callet at the end to clean up all services previously initialized

    	virtual void onShow() override {
        	OVL_LOG_INFO("OverlayTest::onShow: overlay visible");
    	}    // Called before overlay wants to change from invisible to visible state
    	virtual void onHide() override {
        	OVL_LOG_INFO("OverlayTest::onHide: overlay hidden");
    	}    // Called before overlay wants to change from visible to invisible state

    	virtual std::unique_ptr<tsl::Gui> loadInitialGui() override {
        	OVL_LOG_INFO("OverlayTest::loadInitialGui: creating GuiTest");
        	auto gui = initially<GuiTest>();  // Initial Gui to load. It's possible to pass arguments to it's constructor like this
        	OVL_LOG_INFO("OverlayTest::loadInitialGui: GuiTest created ok=%s", boolText(gui != nullptr));
        	return gui;
    	}
};

int main(int argc, char **argv) {
	OVL_LOG_INFO("main: sys-ftpd-ovl v%s starting (argc=%d)", OVL_VERSION, argc);
	OVL_LOG_INFO("main: auto-update: no in-app updater; host-side check is scripts/check_updates.py");
    int loopRc = tsl::loop<OverlayTest>(argc, argv);
	OVL_LOG_INFO("main: tsl::loop returned rc=%d, exiting", loopRc);
    return loopRc;
}
